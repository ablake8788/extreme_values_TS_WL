"""Original background music for the video (synthesized here, no samples): 100 BPM, 88.8 s, 48 kHz stereo.
Pads + plucked arpeggio from the start, bass and soft drums from bar 5, outro and fade at the end.
  python music.py            writes music.wav next to this file
"""
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

SR, BPM, LENGTH = 48000, 100, 88.8
BEAT = 60 / BPM
N = int(SR * LENGTH)
rng = np.random.default_rng(7)
HERE = Path(__file__).resolve().parent

def hz(m):                      # MIDI note -> Hz
    return 440.0 * 2 ** ((m - 69) / 12)

# chords, two bars each (8 beats): Cmaj9, Am9, Fmaj9, G6/9 - voicings in MIDI
CHORDS = [[48, 55, 59, 62, 64], [45, 52, 55, 60, 64], [41, 48, 52, 57, 64], [43, 50, 55, 59, 64]]
BASS = [36, 33, 29, 31]

def env(n, a, r, sustain=True):
    e = np.ones(n)
    ai, ri = int(a * SR), int(r * SR)
    if ai: e[:ai] = np.linspace(0, 1, ai)
    if ri and sustain: e[-ri:] *= np.linspace(1, 0, ri)
    return e

L, R = np.zeros(N), np.zeros(N)
wet_l, wet_r = np.zeros(N), np.zeros(N)

def add(sig, at, pan=0.0, wet=0.0, gain=1.0):
    i = int(at * SR)
    if i >= N: return
    sig = sig[: N - i] * gain
    gl, gr = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    L[i:i + len(sig)] += sig * gl * (1 - wet); R[i:i + len(sig)] += sig * gr * (1 - wet)
    wet_l[i:i + len(sig)] += sig * gl * wet; wet_r[i:i + len(sig)] += sig * gr * wet

bars = int(np.ceil(LENGTH / (4 * BEAT)))
for b in range(0, bars, 2):                       # pads
    ch = CHORDS[(b // 2) % 4]
    dur = 8 * BEAT + 1.2
    t = np.arange(int(dur * SR)) / SR
    for k, m in enumerate(ch):
        f = hz(m + 12)
        s = sum(np.sin(2 * np.pi * f * (1 + d) * t + p) for d, p in ((-0.003, 0), (0.0, 1.1), (0.0035, 2.3)))
        s += 0.25 * np.sin(2 * np.pi * 2 * f * t)
        s *= env(len(t), 1.4, 1.6) * (0.9 + 0.1 * np.sin(2 * np.pi * 0.2 * t + k))
        add(s / 3, b * 4 * BEAT, pan=(k - 2) * 0.25, wet=0.55, gain=0.035)

pattern = [0, 2, 3, 4, 3, 2, 1, 2]               # chord-tone index per 8th note
for e8 in range(int(LENGTH / (BEAT / 2))):        # plucked arpeggio
    at = e8 * BEAT / 2
    if at > LENGTH - 2.5: break
    bar = int(at // (4 * BEAT)); ch = CHORDS[(bar // 2) % 4]
    m = ch[pattern[e8 % 8]] + 24 - (12 if pattern[e8 % 8] >= 3 else 0)
    if e8 % 16 == 14: m += 2
    f, d = hz(m), 0.9
    t = np.arange(int(d * SR)) / SR
    s = (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 9) + 0.12 * np.sin(2 * np.pi * 3 * f * t) * np.exp(-t * 14))
    s *= np.exp(-t * 5.5) * env(len(t), 0.004, 0.05)
    vel = 0.75 + 0.25 * (e8 % 2 == 0) + 0.05 * rng.standard_normal()
    add(s, at, pan=0.35 if e8 % 2 else -0.35, wet=0.35, gain=0.05 * vel * (0.6 if at < 4 * BEAT * 2 else 1.0))

DRUMS_IN, DRUMS_OUT = 4 * 4 * BEAT, 35 * 4 * BEAT
for beat in range(int(LENGTH / BEAT)):             # bass, kick, hats
    at = beat * BEAT
    bar = int(at // (4 * BEAT)); ch_i = (bar // 2) % 4
    if DRUMS_IN <= at < LENGTH - 3:
        if beat % 4 in (0, 2) or (beat % 4 == 3):
            d = BEAT * (1.6 if beat % 4 == 0 else 0.9)
            t = np.arange(int(d * SR)) / SR
            f = hz(BASS[ch_i] + (7 if beat % 4 == 3 else 0))
            s = np.sin(2 * np.pi * f * t) + 0.2 * np.sin(2 * np.pi * 2 * f * t)
            s *= env(len(t), 0.01, 0.15) * np.exp(-t * 1.2)
            add(s, at + (BEAT / 2 if beat % 4 == 3 else 0), wet=0.05, gain=0.09)
    if DRUMS_IN <= at < DRUMS_OUT:
        if beat % 2 == 0:                          # soft kick on 1 and 3
            t = np.arange(int(0.32 * SR)) / SR
            ph = 2 * np.pi * np.cumsum(50 + 70 * np.exp(-t * 28)) / SR
            add(np.sin(ph) * np.exp(-t * 11), at, gain=0.16)
        if beat % 4 == 2:                          # light clap / rim on 3
            t = np.arange(int(0.18 * SR)) / SR
            nz = rng.standard_normal(len(t)); nz = np.diff(np.concatenate([[0], nz]))
            add(nz * np.exp(-t * 30), at, wet=0.4, gain=0.02)
        for h in (0, 1):                           # hats on 8ths
            t = np.arange(int(0.06 * SR)) / SR
            nz = rng.standard_normal(len(t)); nz = np.diff(np.diff(np.concatenate([[0, 0], nz])))
            add(nz * np.exp(-t * 70), at + h * BEAT / 2, pan=0.25, gain=0.006 * (1.3 if h else 0.8))

# reverb: decaying noise impulse response
irn = int(2.2 * SR); t = np.arange(irn) / SR
ir_l = rng.standard_normal(irn) * np.exp(-t * 2.6); ir_r = rng.standard_normal(irn) * np.exp(-t * 2.6)
ir_l /= np.sqrt((ir_l ** 2).sum()); ir_r /= np.sqrt((ir_r ** 2).sum())
L += fftconvolve(wet_l, ir_l)[:N] * 0.9; R += fftconvolve(wet_r, ir_r)[:N] * 0.9
L += wet_l * 0.3; R += wet_r * 0.3

mix = np.stack([L, R], axis=1)
fade_in, fade_out = int(0.4 * SR), int(3.0 * SR)
mix[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
mix[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None] ** 1.5
mix = np.tanh(mix * 1.4) / np.tanh(1.4)            # gentle glue
rms = np.sqrt((mix ** 2).mean())
mix *= 10 ** (-17 / 20) / rms                      # about -17 dBFS RMS
peak = np.abs(mix).max()
if peak > 0.89: mix *= 0.89 / peak                 # -1 dBFS peak
pcm = (mix * 32767).astype("<i2")

import wave
with wave.open(str(HERE / "music.wav"), "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
x = pcm.astype(float) / 32767
print("music.wav", LENGTH, "s, RMS", round(20 * np.log10(np.sqrt((x ** 2).mean())), 1), "dBFS, peak", round(20 * np.log10(np.abs(x).max()), 1), "dBFS")
