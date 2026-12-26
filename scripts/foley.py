"""Procedural stereo surf and wet impacts from frame-level simulation measurements."""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import tempfile
import wave

import numpy as np

RATE = 48000
SOUND_SPEED = 343.0
HOP = 4096


def number(obj, key, low=0, high=math.inf):
    x = obj.get(key)
    if type(x) not in (float, int) or not math.isfinite(x) or not low <= x <= high:
        raise ValueError(f"Invalid {key}")
    return x


def schedule(data, listener, yaw, solo):
    """Convert absolute event times to arrival samples without accumulating rounding."""
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise ValueError("Expected an object with an events list")
    fps = Fraction(str(data.get("fps")))
    frames = data.get("frames")
    if type(frames) is not int or frames < 1 or not 0 < fps <= 1000:
        raise ValueError("Invalid frame count or fps")
    samples = round(frames * RATE / fps)
    if 4 * samples + 36 > 0xffffffff:
        raise ValueError("Take exceeds RIFF WAV capacity. Split it into shorter shots.")
    theta = math.radians(yaw)
    arrivals, late = [], 0
    for e in data["events"]:
        if not isinstance(e, dict) or e.get("kind") not in ("surf", "impact"):
            raise ValueError("Unknown event kind")
        frame, count = e.get("frame"), e.get("particles")
        if type(frame) is not int or not 1 <= frame <= frames or type(count) is not int or count < 0:
            raise ValueError("Expected a 1-based frame and a nonnegative integer particle count")
        number(e, "impact", 0, 1)
        number(e, "speed")
        d, pan = number(e, "distance"), number(e, "pan", -1, 1)
        if solo and solo != e["kind"]:
            continue
        # Infer a position on the front half-plane. Positive yaw turns to the right.
        x = d * pan - listener[0]
        z = d * math.sqrt(1 - pan * pan) - listener[1]
        d = math.hypot(x, z)
        if d:
            pan = (x * math.cos(theta) - z * math.sin(theta)) / d
        at = round(float((frame - 1) * RATE / fps) + d * RATE / SOUND_SPEED)
        if at >= samples:
            late += 1
        else:
            arrivals.append(dict(e, at=at, distance=d, pan=pan))
    arrivals.sort(key=lambda e: e["at"])
    return fps, samples, arrivals, late


def spatial(e, width):
    """Equal-power pan. Some low-frequency energy reaches the far ear."""
    return np.sqrt(0.5 * (1 + e["pan"] * np.asarray(width)[..., None] * np.array([-1., 1.])))


def surf_power(e):
    # Sustained swell, breaking water, aerated foam, receding spray.
    n, d, v = e["particles"], e["distance"], e["speed"]
    density = math.sqrt(n / (n + 350))
    rush = v / (v + 1.5)
    crest = math.sqrt(e["impact"])
    drive = density * (0.46 * rush + 0.54 * crest)
    levels = np.array([0.125 * (0.65 + rush), 0.185 * (0.56 + crest),
                       0.100 * (0.40 + crest + 0.45 * rush), 0.065 * (0.55 + rush)])
    # The wash is an extended source. Air absorbs more of the fine spray.
    levels *= drive / math.sqrt(1 + d / 5)
    levels *= np.exp(-d * np.array([0.001, 0.004, 0.010, 0.025]))
    return (levels[:, None] * spatial(e, [0.74, 0.92, 0.96, 0.99])) ** 2


class Wash:
    """Continuous stochastic carriers with causal, frame-driven power envelopes."""

    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        n = 2 * HOP
        f = np.fft.rfftfreq(n, 1 / RATE)[None, :]
        lo = np.array([33., 125., 570., 2700.])[:, None]
        hi = np.array([150., 770., 3400., 10400.])[:, None]
        bands = (f / lo)**2 / np.sqrt((1 + (f / lo)**4) * (1 + (f / hi)**6))
        bands[:, -1] = 0
        self.spectrum = (n / 2) * bands / np.linalg.norm(bands, axis=1, keepdims=True)
        self.window = np.sin(np.pi * (np.arange(n) + 0.5) / n)
        self.overlap = np.zeros((4, 2, HOP))
        self.foam = np.zeros((2, 2 * HOP))
        self.swell = np.zeros((4, 1, 1))
        self.carrier()  # Prime the other half of the first overlap.
        # One-pole filters in block form. State carries across every audio block.
        self.filters = []
        for times in ([0.090, 0.028, 0.018, 0.085], [0.26, 0.105, 0.070, 0.37]):
            a = np.exp(-1 / (RATE * np.array(times)[:, None, None]))
            powers = a ** np.arange(1, HOP + 1)
            self.filters.append((powers, (1 - a) / powers, np.zeros((4, 2, 1))))

    def carrier(self):
        # Constant-power overlap-add avoids a repeating loop or abrupt block seams.
        shape = (4, 3, HOP + 1)
        white = self.rng.standard_normal(shape) + 1j * self.rng.standard_normal(shape)
        noise = np.fft.irfft(white * self.spectrum[:, None, :], axis=-1)
        common = np.array([0.84, 0.44, 0.20, 0.08])[:, None, None]
        stereo = np.sqrt(common) * noise[:, :1] + np.sqrt(1 - common) * noise[:, 1:]
        self.swell = 0.83 * self.swell + 0.09 * self.rng.standard_normal(self.swell.shape)
        stereo *= self.window * np.exp(self.swell)
        out = stereo[:, :, :HOP] + self.overlap
        self.overlap[:] = stereo[:, :, HOP:]
        return out

    def bubbles(self):
        # Short damped bubble resonances. Minnaert approximation at atmospheric pressure.
        self.foam[:, :HOP] = self.foam[:, HOP:]
        self.foam[:, HOP:] = 0
        for _ in range(self.rng.poisson(210 * HOP / RATE)):
            i = self.rng.integers(HOP)
            radius = np.exp(self.rng.uniform(np.log(0.00045), np.log(0.004)))
            freq = 3.26 / radius
            damping = 135 + 0.095 * freq
            t = np.arange(int(8 * RATE / damping)) / RATE
            pop = np.sin(math.tau * freq * t * (1 + 0.55 * t))
            pop *= (1 - np.exp(-4700 * t)) * np.exp(-damping * t)
            self.foam[:, i:i+len(t)] += self.rng.uniform(0.25, 1.45, (2, 1)) * pop
        return self.foam[:, :HOP]

    def block(self, power):
        for decay, scale, state in self.filters:
            power = decay * (state + np.cumsum(power * scale, axis=-1))
            state[:] = power[:, :, -1:]
        carrier = self.carrier()
        carrier[2] += self.bubbles()
        return (carrier * np.sqrt(power)).sum(axis=0)


def collision(e, rng):
    """A contact thump, short spray and a slower turbulent tail."""
    v, n, d = e["speed"], e["particles"], e["distance"]
    rush, mass = v / (v + 1.5), n / (n + 400)
    t = np.arange(int(RATE * 0.48)) / RATE
    freq = rng.uniform(75., 142.) * (1.1 - 0.3 * mass)
    thump = np.sin(math.tau * freq * t * (0.78 + 0.22 * np.exp(-45 * t)))
    thump *= np.exp(-t / (0.023 + 0.028 * mass))
    foam = np.interp(t * 3200, np.arange(1537), rng.standard_normal(1537))
    foam *= np.exp(-t / (0.028 + 0.04 * mass))
    hiss = rng.standard_normal(len(t)) * np.exp(-83 * t - 0.023 * d)
    pulse = (0.95 * thump + 0.65 * foam + (0.24 + 0.35 * rush) * hiss)
    pulse *= (1 - np.exp(-2500 * t)) * np.minimum(1, (0.48 - t) / 0.02)
    pulse *= 0.62 * e["impact"] * (0.58 + rush) / (1 + d / 4)
    return spatial(e, 0.98)[:, None] * pulse


def blocks(events, fps, samples, seed, gain_db):
    # Only one hop plus the longest collision tail remains in audio memory.
    wash_seed, hit_seed = np.random.SeedSequence(seed).spawn(2)
    wash, rng = Wash(wash_seed), np.random.default_rng(hit_seed)
    hits = np.zeros((2, HOP + int(RATE * 0.48)))
    cursor = 0
    active = False
    for start in range(0, samples, HOP):
        length = min(HOP, samples - start)
        power = np.zeros((4, 2, HOP))
        while cursor < len(events) and events[cursor]["at"] < start + length:
            e = events[cursor]
            cursor += 1
            index = e["at"] - start
            if e["kind"] == "surf":
                active = True
                power[:, :, index] += surf_power(e) * float(RATE / fps)
            else:
                sound = collision(e, rng)
                hits[:, index:index+sound.shape[1]] += sound
        audio = hits[:, :length].copy()
        hits[:, :-HOP] = hits[:, HOP:]
        hits[:, -HOP:] = 0
        if active:
            audio += wash.block(power)[:, :length]
        remaining = samples - start - 1 - np.arange(length)
        audio *= 10 ** (gain_db / 20) * np.minimum(1, remaining / (0.024 * RATE))
        # Use the louder ear to drive a shared smooth limiter and preserve direction.
        peak = np.maximum(1e-12, np.max(np.abs(audio), axis=0))
        audio *= 0.86 * np.tanh(peak / 0.86) / peak
        yield np.rint(audio.T * 32767).astype('<i2')


def render(args):
    if args.out.suffix.lower() != '.wav' or args.out.exists() or args.out.is_symlink():
        raise ValueError("Choose a new .wav path")
    if (args.seed < 0 or not -80 <= args.gain_db <= 24 or not math.isfinite(args.yaw)
            or not all(map(math.isfinite, args.listener))):
        raise ValueError("Use a nonnegative seed, gain in -80..24 dB and finite coordinates")
    data = json.loads(args.events.read_text(encoding="utf-8-sig"))
    fps, samples, events, late = schedule(data, args.listener, args.yaw, args.solo)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    peak = energy = 0
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        path = Path(tmp) / "audio.wav"
        with wave.open(str(path), "wb") as dst:
            dst.setparams((2, 2, RATE, samples, 'NONE', 'not compressed'))
            for pcm in blocks(events, fps, samples, args.seed, args.gain_db):
                peak = max(peak, int(np.abs(pcm).max()))
                energy += float(np.square(pcm.astype(float)).sum())
                dst.writeframesraw(pcm.tobytes())
        with wave.open(str(path), "rb") as src:
            if src.getnframes() != samples:
                raise ValueError("Unexpected PCM duration")
        os.link(path, args.out)

    def db(value):
        return round(20 * math.log10(value / 32768), 2) if value else None

    return dict(sample_rate=RATE, samples=samples, duration=samples / RATE, fps=float(fps),
                frames=data['frames'], seed=args.seed, events=len(events), delayed_past_end=late,
                peak_dbfs=db(peak), rms_dbfs=db(math.sqrt(energy / (2 * samples))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--listener", type=float, nargs=2, default=(0., 0.), metavar=("RIGHT", "FORWARD"))
    parser.add_argument("--yaw", type=float, default=0., help="Positive degrees turn right")
    parser.add_argument("--gain-db", type=float, default=0.)
    parser.add_argument("--seed", type=int, default=31)
    parser.add_argument("--solo", choices=("surf", "impact"))
    try:
        print(json.dumps(render(parser.parse_args()), allow_nan=False))
    except (ValueError, OSError, ZeroDivisionError, OverflowError) as error:
        parser.error(str(error))
