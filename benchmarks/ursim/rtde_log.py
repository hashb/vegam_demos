"""Minimal RTDE output client: subscribes to every field the controller offers and keeps every packet."""

import socket
import struct
import time

import numpy as np

V6 = "VECTOR6D"
FIELDS = """timestamp target_q target_qd target_qdd target_current target_moment actual_q actual_qd
actual_current actual_current_window actual_current_as_torque joint_control_output actual_TCP_pose
actual_TCP_speed actual_TCP_force target_TCP_pose target_TCP_speed tcp_offset actual_TCP_acceleration
target_TCP_acceleration joint_temperatures actual_execution_time target_execution_time robot_mode
joint_mode safety_status actual_tool_accelerometer speed_scaling target_speed_fraction actual_momentum
actual_main_voltage actual_robot_voltage actual_robot_current actual_joint_voltage runtime_state
elbow_position elbow_velocity robot_status_bits safety_status_bits tcp_force_scalar
joint_position_deviation_ratio collision_detection_ratio ft_raw_wrench wrench_calc_from_currents
payload payload_cog payload_inertia script_control_line time_scale_source target_gravity control_step
joint_position_deviation_ratios collision_detection_ratios""".split()
FORMAT = {
    "DOUBLE": "d",
    "VECTOR6D": "6d",
    "VECTOR3D": "3d",
    "INT32": "i",
    "UINT32": "I",
    "UINT64": "Q",
    "VECTOR6INT32": "6i",
    "BOOL": "?",
    "UINT8": "B",
}


class Rtde:
    def __init__(self, host="127.0.0.1", port=30004, fields=FIELDS, frequency=500.0):
        self.sock = socket.create_connection((host, port), 5)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buffer = b""
        self._send("V", struct.pack(">H", 2))
        assert self._reply("V") == b"\x01", "RTDE protocol 2 refused"
        # Ask field by field first: one unknown name would make the controller reject the whole recipe.
        self.types = {}
        for name in fields:
            kind = self._setup([name], frequency)[0]
            if kind != "NOT_FOUND":
                self.types[name] = kind
        self.missing = [f for f in fields if f not in self.types]
        self.sock.close()
        self.sock = socket.create_connection((host, port), 5)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buffer = b""
        self._send("V", struct.pack(">H", 2))
        self._reply("V")
        self._setup(list(self.types), frequency)
        self.format = struct.Struct(">" + "".join(FORMAT[t] for t in self.types.values()))
        self.packets = []  # (host receive time, payload)

    def _send(self, kind, payload=b""):
        self.sock.sendall(struct.pack(">HB", len(payload) + 3, ord(kind)) + payload)

    def _packet(self):
        while True:
            if len(self.buffer) >= 3:
                size, kind = struct.unpack(">HB", self.buffer[:3])
                if len(self.buffer) >= size:
                    payload, self.buffer = self.buffer[3:size], self.buffer[size:]
                    return chr(kind), payload
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError("RTDE connection closed")
            self.buffer += data

    def _reply(self, kind):
        while True:
            got, payload = self._packet()
            if got == kind:
                return payload

    def _setup(self, names, frequency):
        self._send("O", struct.pack(">d", frequency) + ",".join(names).encode())
        return self._reply("O")[1:].decode().split(",")

    def start(self):
        self._send("S")
        assert self._reply("S") == b"\x01", "RTDE start refused"

    def step(self):
        """Wait for the next data packet, store it, and return it."""
        payload = self._reply("U")
        self.packets.append((time.perf_counter(), payload[1:]))
        return self.packets[-1]

    def arrays(self):
        rows = np.array([self.format.unpack(p) for _, p in self.packets], dtype=float)
        out, column = {"host_time": np.array([t for t, _ in self.packets])}, 0
        for name, kind in self.types.items():
            width = struct.calcsize(FORMAT[kind]) // struct.calcsize(FORMAT[kind][-1])
            block = rows[:, column : column + width]
            out[name] = block[:, 0] if width == 1 else block
            column += width
        return out


if __name__ == "__main__":
    r = Rtde()
    print("missing", r.missing)
    r.start()
    end = time.perf_counter() + 5
    while time.perf_counter() < end:
        r.step()
    a = r.arrays()
    h, t = np.diff(a["host_time"]) * 1e3, np.diff(a["timestamp"]) * 1e3
    print("packets", len(h) + 1, "robot span", np.ptp(a["timestamp"]), "host span", np.ptp(a["host_time"]))
    print("host dt ms p1/50/99/max", np.percentile(h, [1, 50, 99, 100]).round(3))
    print("robot dt ms unique", np.unique(t.round(3), return_counts=True))
    for k in (
        "robot_mode",
        "safety_status",
        "payload",
        "target_execution_time",
        "actual_execution_time",
        "target_moment",
        "actual_current",
        "actual_current_as_torque",
        "actual_q",
        "target_gravity",
    ):
        if k in a:
            print(k, a[k][-1])
