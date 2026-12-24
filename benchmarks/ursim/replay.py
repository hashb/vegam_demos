"""Stream the planned motions to URSim with servoj(), one setpoint per 2 ms controller step, over RTDE.

The simulator does not have to run in real time: every RTDE packet is one controller step, and each
packet is answered with the next four setpoints. The controller uses one per step and echoes its number,
so a late packet from this side neither skips nor repeats a setpoint unless it is over three steps late.
"""

import argparse
import csv
import gc
import socket
import struct
import time
from collections import defaultdict

import numpy as np

from rtde_log import FIELDS, Rtde

HOST = "127.0.0.1"  # run.sh runs this inside the simulator's own network, so it cannot reach a real robot
DT, SETTLE = 0.002, 0.5
SCRIPT = """def vegam_replay():
  set_target_payload({payload}, [0, 0, 0], [0, 0, 0, 0, 0, 0])
  write_output_integer_register(24, -1)
  write_output_integer_register(25, 0)
  movej({start}, a=1.5, v=1.5)
  sleep(0.5)
  write_output_integer_register(25, 1)
  while read_input_integer_register(24) != 0:
    sync()
  end
  n = 0
  while True:
    first = read_input_integer_register(24)
    if first < 0:
      break
    end
    k = n - first
    if k > 3:
      k = 3
      n = n - 1
    end
    r = 24 + 6 * k
    q = [{joints}]
    write_output_integer_register(24, n)
    servoj(q, 0, 0, {dt}, {lookahead}, {gain})
    n = n + 1
  end
  stopj(5)
  write_output_integer_register(25, 2)
end
"""


def connect(port, timeout=120):
    deadline = time.monotonic() + timeout  # the simulator takes a while to start
    while True:
        try:
            return socket.create_connection((HOST, port), 5)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def power_on():
    with connect(29999) as s:
        s.settimeout(90)  # the first answer comes once PolyScope has started
        f = s.makefile("rw", newline="\n")
        f.readline()

        def ask(command):
            f.write(command + "\n")
            f.flush()
            return f.readline().strip()

        deadline = time.monotonic() + 90
        while "RUNNING" not in (mode := ask("robotmode")):
            if time.monotonic() > deadline:
                raise RuntimeError(f"The simulated arm did not start: {mode}")
            if "POWER_OFF" in mode:
                ask("power on")
            elif "IDLE" in mode:
                ask("brake release")
            time.sleep(1)


def load(path):
    motions = defaultdict(list)
    with open(path) as f:
        for row in csv.DictReader(f):
            motions[row["length"]].append(row)
    out = {}
    for name, rows in motions.items():
        out[name] = {
            k: np.array([[float(r[f"{k}{j}"]) for j in range(1, 7)] for r in rows])
            for k in ("q", "qd", "qdd", "qddd", "tau")
        }
        out[name]["t"] = np.array([float(r["t"]) for r in rows])
    return out


class Setpoints:
    """RTDE input recipe: the next four setpoints and the number of the first."""

    def __init__(self, rtde):
        self.rtde = rtde
        names = [f"input_double_register_{i}" for i in range(24, 48)] + ["input_int_register_24"]
        rtde._send("I", ",".join(names).encode())
        reply = rtde._reply("I")
        assert reply[0] and b"NOT_FOUND" not in reply and b"IN_USE" not in reply, reply
        self.recipe = reply[0]

    def send(self, window, first):
        self.rtde._send("U", struct.pack(">B24di", self.recipe, *window.ravel(), first))


def run(name, motion, args):
    r = Rtde(HOST, fields=FIELDS + ["output_int_register_24", "output_int_register_25"])
    setpoints = Setpoints(r)
    stage = list(r.types).index("output_int_register_25")
    offset = struct.calcsize(
        ">"
        + "".join(
            {
                "DOUBLE": "d",
                "VECTOR6D": "6d",
                "VECTOR3D": "3d",
                "INT32": "i",
                "UINT32": "I",
                "UINT64": "Q",
                "VECTOR6INT32": "6i",
            }[t]
            for t in list(r.types.values())[:stage]
        )
    )
    read_stage = lambda packet: struct.unpack_from(">i", packet[1], offset)[0]
    read_echo = lambda packet: struct.unpack_from(">i", packet[1], offset - 4)[0]
    assert list(r.types)[stage - 1] == "output_int_register_24"
    r.start()
    setpoints.send(np.tile(motion["q"][0], (4, 1)), -1)
    script = SCRIPT.format(
        joints=", ".join(f"read_input_float_register(r + {j})" for j in range(6)),
        payload=args.payload,
        start=motion["q"][0].tolist(),
        dt=DT,
        lookahead=args.lookahead,
        gain=args.gain,
    )
    with socket.create_connection((HOST, 30002), 5) as s:
        s.sendall(script.encode())
        deadline = time.perf_counter() + 30
        seen_reset = False
        while True:
            value = read_stage(r.step())
            seen_reset |= value == 0
            if seen_reset and value == 1:
                break
            if time.perf_counter() > deadline:
                raise RuntimeError(f"{name}: the program did not reach the start pose")
    r.packets.clear()
    q = np.vstack([motion["q"], np.repeat(motion["q"][-1:], round(SETTLE / DT), axis=0)])
    gc.disable()
    for _i in range(50):  # a short lead-in at the start pose
        r.step()
    window = lambda first: q[np.minimum(np.arange(first, first + 4), len(q) - 1)]
    first = 0
    while first < len(q):
        setpoints.send(window(first), first)
        first = max(first, read_echo(r.step()) + 1)
    setpoints.send(window(first), -1)
    for _i in range(100):
        r.step()
    gc.enable()
    data = r.arrays()
    r.sock.close()
    np.savez_compressed(f"{args.out}/{name}.npz", **data, **{f"plan_{k}": v for k, v in motion.items()})
    seq = data["output_int_register_24"].astype(int)
    used = seq[seq >= 0]
    wall, sim = np.diff(data["host_time"]) * 1e3, np.diff(data["timestamp"]) * 1e3
    steps = np.diff(used)
    print(
        f"{name}: {len(q)} setpoints, controller steps of 2 ms: {np.allclose(sim, 2, atol=1e-3)}, "
        f"skipped {len(q) - len(np.unique(used[used < len(q)]))}, "
        f"repeated steps {np.sum(steps[used[1:] < len(q) - 1] == 0)}; "
        f"wall ms/step median {np.median(wall):.2f} p99 {np.percentile(wall, 99):.2f} max {wall.max():.1f}; "
        f"safety {set(data['safety_status'].astype(int))}, payload {data['payload'][-1]}, "
        f"speed scaling min {data['speed_scaling'].min():.3f}"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--motions", default="motions.csv")
    p.add_argument("--only", nargs="*")
    p.add_argument("--out", default="runs")
    p.add_argument("--payload", type=float, default=5.0)
    p.add_argument("--lookahead", type=float, default=0.03)
    p.add_argument("--gain", type=float, default=2000)
    args = p.parse_args()
    power_on()
    for name, motion in load(args.motions).items():
        if not args.only or name in args.only:
            run(name, motion, args)
