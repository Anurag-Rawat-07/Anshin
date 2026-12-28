"""Puts the caller somewhere: noise and line faults for the audio calls. numpy only.

``Environment.line`` changes what the caller says (slower, softer). ``Environment.mic`` changes
every 10 ms of the microphone, also while nobody speaks: a busy hall does not stop between two
sentences. The faults are made by us, with a fixed seed, so every run hears the same ones.
"""

from __future__ import annotations

import numpy as np

SR = 16000
FRAME = SR // 100  # 10 ms
SPEECH_RMS = 3000.0  # the caller's own level, about -21 dBFS
#: how much louder than the background the caller is, in dB. No noise suppression: a browser or
#: WhatsApp has some, so a real call can be better. The agent's speech detector reacts the same to
#: the busy hall at 8 and at 20 dB, and not at all to the traffic.
SNR_DB = {"busy-hall": 8.0, "traffic": 8.0, "second-person": 10.0}
ENVIRONMENTS = (
    "quiet-room", "busy-hall", "traffic", "phone-line", "dropped-packets", "second-person",
    "interrupting", "slow-soft",
)  # fmt: skip
SOFT = 0.2  # 14 dB below the normal level
LOSS_BEGINS, LOSS_ENDS = 0.04, 0.5  # per 20 ms packet: about 7% lost, in short bursts


def rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(a.astype(np.float64))))) if a.size else 0.0


def blocks(a: np.ndarray, size: int = FRAME) -> np.ndarray:
    """The level of each 10 ms."""
    n = len(a) // size
    return np.sqrt(np.mean(np.square(a[: n * size].astype(np.float64)).reshape(n, size), axis=1))


def speech_level(a: np.ndarray, target: float = SPEECH_RMS) -> np.ndarray:
    """Scales a line so that its spoken part has this level; pauses do not count."""
    level = blocks(a)
    spoken = level[level > 0.1 * level.max()] if level.size and level.max() else level
    now = float(np.sqrt(np.mean(np.square(spoken)))) if spoken.size else 0.0
    return a.astype(np.float64) * (target / now) if now else a.astype(np.float64)


def fir(low: float, high: float, rate: int = SR, taps: int = 101) -> np.ndarray:
    """A band-pass filter (windowed sinc)."""
    n = np.arange(taps) - (taps - 1) / 2
    ideal = 2 * high / rate * np.sinc(2 * high / rate * n) - 2 * low / rate * np.sinc(
        2 * low / rate * n
    )
    return ideal * np.hamming(taps)


class Filter:
    """A filter that remembers the end of the last frame, so frames join without clicks."""

    def __init__(self, taps: np.ndarray) -> None:
        self.taps, self.past = taps, np.zeros(len(taps) - 1)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        joined = np.concatenate([self.past, x])
        self.past = joined[len(joined) - len(self.past) :]
        return np.convolve(joined, self.taps, "valid")


def mu_law(x: np.ndarray) -> np.ndarray:
    """8-bit mu-law and back, as on a phone line (G.711)."""
    mu, y = 255.0, np.clip(x / 32768.0, -1, 1)
    code = np.round(np.sign(y) * np.log1p(mu * np.abs(y)) / np.log1p(mu) * 127) / 127
    return np.sign(code) * (np.power(1 + mu, np.abs(code)) - 1) / mu * 32768.0


def babble(voices: list[np.ndarray], rng: np.random.Generator, seconds: int = 20) -> np.ndarray:
    """Eight people at once, none of them clear."""
    out = np.zeros(seconds * SR)
    for i in range(8):
        v = speech_level(voices[i % len(voices)])
        out += np.resize(np.concatenate([v, np.zeros(SR // 2)]), out.size)[
            (np.arange(out.size) + rng.integers(out.size)) % out.size
        ]
    return out


def road(rng: np.random.Generator, seconds: int = 20) -> np.ndarray:
    """Engines (low noise that comes and goes) and a horn now and then."""
    n = seconds * SR
    engines = Filter(fir(40, 900))(rng.normal(size=n))
    t = np.arange(n) / SR
    engines *= 1 + 0.6 * np.sin(2 * np.pi * t / 7) * np.sin(2 * np.pi * t / 3.1)
    out = engines / rms(engines)
    for at in (3.0, 9.5, 10.1, 16.0):
        horn = (t >= at) & (t < at + 0.35)
        out[horn] += 1.5 * (np.sin(2 * np.pi * 430 * t[horn]) + np.sin(2 * np.pi * 540 * t[horn]))
    return out


def slower(speech: np.ndarray, pause_s: float = 0.6) -> np.ndarray:
    """A pause at each short gap between words, at least one second after the last one."""
    level = blocks(speech)
    quiet = level < 0.12 * level.max()
    out, begin, last = [], 0, 0
    for i in range(3, len(quiet)):
        if quiet[i - 3 : i + 1].all() and i - last > 100 and not quiet[i:].all():
            out += [speech[begin : i * FRAME], np.zeros(int(pause_s * SR))]
            begin, last = i * FRAME, i
    return np.concatenate([*out, speech[begin:]])


class Environment:
    def __init__(self, name: str, voices: list[np.ndarray] = (), seed: int = 7) -> None:
        """``voices``: other people's speech, for the busy hall and the second person."""
        if name not in ENVIRONMENTS:
            raise ValueError(f"unknown environment {name!r}")
        self.name, self._rng = name, np.random.default_rng(seed)
        self._at, self._lost, self._odd = 0, False, False
        self._down, self._up = Filter(fir(300, 3400)), Filter(2 * fir(0, 3400))
        back = np.zeros(0)
        if name == "busy-hall":
            back = babble(list(voices), self._rng)
        elif name == "traffic":
            back = road(self._rng)
        elif name == "second-person":
            pause = np.zeros(4 * SR)  # talks about half of the time
            back = np.concatenate([np.append(pause, speech_level(v)) for v in voices])
        if back.size:
            level = rms(back) if name != "second-person" else SPEECH_RMS
            back = back * (SPEECH_RMS / 10 ** (SNR_DB[name] / 20) / level)
        self._back = back

    def line(self, speech: np.ndarray) -> np.ndarray:
        out = speech_level(speech)
        if self.name == "slow-soft":
            out = slower(out) * SOFT
        return np.clip(out, -32768, 32767).astype(np.int16)

    def mic(self, frame: np.ndarray) -> np.ndarray:
        out = frame.astype(np.float64) + self._rng.normal(scale=8.0, size=frame.size)
        if self._back.size:
            out += self._back[(self._at + np.arange(frame.size)) % self._back.size]
            self._at += frame.size
        if self.name == "phone-line":
            narrow = mu_law(self._down(out)[::2])
            wide = np.zeros(frame.size)
            wide[::2] = narrow
            out = self._up(wide)
        if self.name == "dropped-packets":
            if not self._odd:  # a packet is two frames
                self._lost = self._rng.random() < (1 - LOSS_ENDS if self._lost else LOSS_BEGINS)
            self._odd = not self._odd
            out = np.zeros(frame.size) if self._lost else out
        return np.clip(out, -32768, 32767).astype(np.int16)
