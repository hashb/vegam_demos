#!/usr/bin/env python3
"""Music bed for the vegam promo, synthesized from scratch (no samples, no third-party audio).

84 BPM by default, 14 bars (40 s), A minor. Intro (2 bars), impact + title (1 bar), drop (6 bars),
filtered breakdown with riser (2 bars), second drop for the montage (2 bars), impact + outro (2 bars),
timed to the cut in fx.js.
  pip install numpy scipy
  python music.py OUT.wav [BPM]
"""
import sys
import wave

import numpy as np
from scipy.signal import butter, fftconvolve, lfilter, sosfilt

SR = 48000
BPM = float(sys.argv[2]) if len(sys.argv) > 2 else 84.0
BEAT = 60 / BPM
BAR = 4 * BEAT
NBARS = 14
TOTAL = NBARS * BAR + 1.5  # tail for reverb
N = int(TOTAL * SR)
rng = np.random.default_rng(7)


def note(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def t_(d):
    return np.arange(int(d * SR)) / SR


def place(buf, sig, at, gain=1.0):
    i = int(round(at * SR))
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += gain * sig[: j - i]


def saw(f, d, detune=0.0, phase=0.0):
    t = t_(d)
    ph = (f * (1 + detune) * t + phase) % 1.0
    return 2 * ph - 1


def adsr(d, a=0.005, dec=0.1, s=0.6, r=0.1):
    n = int(d * SR)
    t = np.arange(n) / SR
    env = np.where(t < a, t / max(a, 1e-6), s + (1 - s) * np.exp(-(t - a) / max(dec, 1e-6)))
    rel = int(r * SR)
    if rel and n > rel:
        env[-rel:] *= np.linspace(1, 0, rel)
    return env


def lp(x, fc, q=0.7):
    fc = min(max(fc, 30), SR / 2 * 0.95)
    sos = butter(2, fc, "low", fs=SR, output="sos")
    return sosfilt(sos, x)


def hp(x, fc):
    sos = butter(2, fc, "high", fs=SR, output="sos")
    return sosfilt(sos, x)


def sweep_lp(x, fcs, block=512):
    """Time-varying low-pass: cutoff per block from array fcs (same length as x)."""
    y = np.zeros_like(x)
    zi = np.zeros(2)
    for i in range(0, len(x), block):
        fc = float(np.clip(fcs[min(i, len(fcs) - 1)], 40, SR * 0.45))
        b, a = butter(2, fc, "low", fs=SR)
        y[i:i + block], zi = lfilter(b, a, x[i:i + block], zi=zi)
    return y


def reverb_ir(seconds, seed):
    r = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    ir = r.standard_normal(n) * np.exp(-t * 6.9 / seconds)
    ir = lp(ir, 6000)
    ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))
    return ir / np.sqrt(np.sum(ir ** 2))


# ---------- instruments ----------
def kick():
    t = t_(0.45)
    f = 48 + 110 * np.exp(-t * 38)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7.5)
    click = rng.standard_normal(len(t)) * np.exp(-t * 400) * 0.25
    return np.tanh(1.6 * (body + click)) * 0.95


def clap():
    t = t_(0.35)
    noise = rng.standard_normal(len(t))
    env = np.zeros_like(t)
    for k, off in enumerate([0, 0.011, 0.022]):
        env += (t >= off) * np.exp(-np.maximum(t - off, 0) * (180 if k < 2 else 22))
    x = noise * env
    sos = butter(2, [900, 4500], "band", fs=SR, output="sos")
    return sosfilt(sos, x) * 0.8


def hat(open_=False):
    t = t_(0.25 if open_ else 0.06)
    x = hp(rng.standard_normal(len(t)), 7000)
    return x * np.exp(-t * (14 if open_ else 80)) * 0.35


def impact():
    t = t_(3.0)
    boom = np.sin(2 * np.pi * np.cumsum(30 + 60 * np.exp(-t * 4)) / SR) * np.exp(-t * 1.4)
    noise = lp(rng.standard_normal(len(t)), 2500) * np.exp(-t * 3) * 0.6
    return np.tanh(1.3 * (boom + noise))


def riser(d):
    t = t_(d)
    x = rng.standard_normal(len(t))
    fcs = 300 * (40 ** (t / d))
    y = sweep_lp(x, fcs) * (t / d) ** 2
    tone = saw(110, d) * 0
    return (y + tone) * 0.5


def reverse_swell(d):
    t = t_(d)
    x = lp(rng.standard_normal(len(t)), 3000) * (t / d) ** 3
    return x * 0.5


def pad_chord(ms, d, bright=1200):
    t = t_(d)
    x = np.zeros(len(t))
    for m in ms:
        for dt in (-0.006, 0.0, 0.0065):
            x += saw(note(m), d, dt, phase=rng.random())
    x /= 3 * len(ms)
    x = lp(x, bright)
    env = np.minimum(1, t / 0.4) * np.minimum(1, (d - t) / 0.3)
    return x * env


def bass_note(m, d, cutoff=700):
    t = t_(d)
    x = 0.6 * saw(note(m), d) + 0.4 * np.sin(2 * np.pi * note(m) * t)
    fc_env = cutoff * (1 + 3 * np.exp(-t * 18))
    x = sweep_lp(x, fc_env, block=128)
    return x * adsr(d, 0.003, 0.08, 0.7, 0.02)


def pluck(m, d=0.35, bright=3500):
    t = t_(d)
    x = 0.5 * saw(note(m), d, 0.003) + 0.5 * saw(note(m), d, -0.003)
    x = sweep_lp(x, bright * np.exp(-t * 9) + 400, block=128)
    return x * np.exp(-t * 7)


# ---------- arrangement ----------
L = np.zeros(N)  # mono busses, widened at the end
drums = np.zeros(N)
bass = np.zeros(N)
pads = np.zeros(N)
arp = np.zeros(N)
fx = np.zeros(N)

# Am9 - Fmaj7 - Cadd9 - G6 (MIDI)
CH = [[57, 60, 64, 67, 71], [53, 57, 60, 64], [48, 55, 62, 64], [55, 59, 62, 64]]
ROOT = [45, 41, 48, 43]
ARP = [[69, 72, 76, 79], [65, 69, 72, 76], [67, 72, 74, 76], [67, 71, 74, 79]]


def bar_t(b):
    return b * BAR


drop_bars = list(range(3, 8)) + list(range(10, 12))  # bars with full beat
break_bars = [8, 9]
# pads everywhere, brighter in drops
for b in range(NBARS):
    c = b % 4
    bright = 700 if b < 2 else (2600 if b in drop_bars else 1200)
    place(pads, pad_chord(CH[c], BAR + 0.35, bright), bar_t(b), 0.55)

# intro arpeggio (sparse, 8ths) bars 0-2, sweeping open
for b in range(0, 3):
    for k in range(8):
        m = ARP[b % 4][k % 4] + (12 if k >= 4 else 0)
        place(arp, pluck(m, 0.4, 1200 + 900 * b + 150 * k), bar_t(b) + k * BEAT / 2, 0.32)

# drops: kick 4otf, clap 2&4, hats 16ths, bass 8ths, arp 16ths
for b in drop_bars:
    c = b % 4
    for k in range(4):
        place(drums, kick(), bar_t(b) + k * BEAT, 1.0)
        if k in (1, 3):
            place(drums, clap(), bar_t(b) + k * BEAT, 0.55)
        place(drums, hat(True), bar_t(b) + k * BEAT + BEAT / 2, 0.22)
    for k in range(16):
        if k % 2 == 1:
            place(drums, hat(), bar_t(b) + k * BEAT / 4, 0.3 + 0.12 * (k % 4 == 3))
    for k in range(8):
        m = ROOT[c] + (12 if k % 2 else 0)
        place(bass, bass_note(m, BEAT / 2 * 0.92, 500 + 60 * (b - 3)), bar_t(b) + k * BEAT / 2, 0.55)
    pat = [0, 2, 1, 3, 2, 0, 3, 1]
    for k in range(16):
        m = ARP[c][pat[k % 8]] + (12 if (k // 8) else 0)
        place(arp, pluck(m, 0.25, 2600 + 300 * (k % 4)), bar_t(b) + k * BEAT / 4, 0.22)

# breakdown: filtered arp + half-time kick, riser into bar 10
for b in break_bars:
    c = b % 4
    for k in range(16):
        m = ARP[c][[0, 2, 1, 3][k % 4]]
        place(arp, pluck(m, 0.3, 900 + 160 * (k + 16 * (b - 8))), bar_t(b) + k * BEAT / 4, 0.2)
    place(bass, bass_note(ROOT[c], BAR * 0.95, 300), bar_t(b), 0.45)
place(drums, kick(), bar_t(8), 0.9)
place(fx, riser(BAR * 2), bar_t(8), 0.55)
# snare roll at the end of bar 9
for k in range(16):
    place(drums, clap(), bar_t(9) + 2 * BEAT + k * BEAT / 8, 0.12 + 0.03 * k)

# outro bars 12-13: pads + slow arp, kick on the downbeat only
for b in (12, 13):
    for k in range(8):
        m = ARP[b % 4][k % 4] + 12
        place(arp, pluck(m, 0.6, 1800 - 300 * (b - 12)), bar_t(b) + k * BEAT / 2, 0.22 * (1 - 0.4 * (b - 12)))
    place(bass, bass_note(ROOT[b % 4], BAR * 0.9, 250), bar_t(b), 0.4)

# impacts and swells
place(fx, reverse_swell(BAR), bar_t(1), 0.6)
for b in (2, 3, 10, 12):
    place(fx, impact(), bar_t(b), 0.9 if b != 3 else 0.6)
place(fx, riser(BAR), bar_t(2), 0.35)
place(fx, riser(BAR), bar_t(11), 0.3)

# sidechain: duck pads/bass/arp after each kick in drop bars
duck = np.ones(N)
dk = 1 - 0.65 * np.exp(-t_(BEAT) * 11)
for b in drop_bars:
    for k in range(4):
        i = int(bar_t(b + k / 4) * SR)
        j = min(N, i + len(dk))
        duck[i:j] = np.minimum(duck[i:j], dk[: j - i])
pads *= duck
bass *= 0.4 + 0.6 * duck
arp *= 0.5 + 0.5 * duck

# delay on arp (dotted 8th), reverb sends
d_samples = int(0.75 * BEAT * SR)
arp_d = arp.copy()
for k in range(1, 5):
    arp_d[d_samples * k:] += arp[: -d_samples * k] * (0.42 ** k)

irL, irR = reverb_ir(2.8, 1), reverb_ir(2.8, 2)
send = 0.6 * pads + 0.5 * arp_d + 0.25 * fx + 0.12 * drums
revL = fftconvolve(send, irL)[:N] * 0.35
revR = fftconvolve(send, irR)[:N] * 0.35

dry = drums + bass + 0.8 * pads + 0.7 * arp_d + fx
# simple stereo: arp delay offset to the right, pads slightly detuned via reverb only
left = dry + revL + 0.15 * np.roll(arp_d, int(0.011 * SR))
right = dry + revR + 0.15 * np.roll(arp_d, int(0.017 * SR))
st = np.stack([left, right], 1)

# master: gentle high-pass, soft clip, fade, normalize to -1 dBFS
st = np.stack([hp(st[:, 0], 28), hp(st[:, 1], 28)], 1)
t = np.arange(N) / SR
end = NBARS * BAR
fade = np.clip((end + 1.2 - t) / 2.4, 0, 1)[:, None]
st = st * fade
st = np.tanh(st / np.max(np.abs(st)) * 1.6)
st *= 10 ** (-1 / 20) / np.max(np.abs(st))
st = st[: int((end + 0.6) * SR)]

out = sys.argv[1] if len(sys.argv) > 1 else "music.wav"
with wave.open(out, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((st * 32767).astype("<i2").tobytes())
print(out, f"{len(st) / SR:.1f} s")
