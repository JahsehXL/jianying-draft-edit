"""Find candidate dialogue accents and pauses in a local, isolated PCM WAV."""
import argparse
import json
import math
import wave
from pathlib import Path

import numpy as np


def read_pcm(path):
    with wave.open(str(path), "rb") as wav:
        channels, rate, width, count = (wav.getnchannels(), wav.getframerate(),
                                         wav.getsampwidth(), wav.getnframes())
        if channels not in (1, 2) or not 8000 <= rate <= 192000:
            raise ValueError("Use a mono/stereo PCM WAV at 8–192 kHz.")
        if count > rate * 600:
            raise ValueError("Analyze dialogue in windows of at most 10 minutes.")
        if width not in (1, 2, 3, 4):
            raise ValueError("Unsupported PCM sample width.")
        data = wav.readframes(count)
    if len(data) != count * channels * width:
        raise ValueError("Truncated PCM WAV.")
    if width == 1:
        values = np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128
    elif width == 3:
        b = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        values = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        values = (values ^ 0x800000) - 0x800000
    else:
        values = np.frombuffer(data, dtype=f"<i{width}")
    values = values.astype(np.float32).reshape(-1, channels) / float(1 << (8*width-1))
    if not len(values):
        return values.reshape(-1), rate
    # Keep the dominant channel so out-of-phase stereo cannot erase speech.
    best = int(np.argmax(np.einsum("ij,ij->j", values, values, dtype=np.float64)))
    return values[:, best], rate


def periodicity(frame, rate):
    """Return a small-window voicing proxy. Irregular noise should score low."""
    step = max(1, rate // 8000)
    x = frame[::step].astype(np.float64)
    x -= x.mean()
    x *= np.hanning(len(x))
    energy = np.dot(x, x)
    if energy < 1e-9:
        return 0.0
    rate = rate / step
    lo, hi = max(1, int(rate / 500)), min(len(x)-1, int(rate / 75))
    correlation = np.correlate(x, x, mode="full")[len(x)-1:]
    return float(max(0, np.max(correlation[lo:hi+1]) / energy))


def _features(samples, rate):
    hop, size = round(rate*.01), round(rate*.04)
    if not len(samples):
        return np.empty(0), np.empty((0, size), dtype=np.float32), hop/rate
    padded = np.pad(samples, (size//2, size//2))
    frames = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop][:math.ceil(len(samples)/hop)]
    # Small batches cap temporary storage when analyzing longer dialogue.
    energy = []
    for i in range(0, len(frames), 1024):
        f = frames[i:i+1024]
        centered = f - f.mean(axis=1, keepdims=True)
        energy.extend(np.sqrt(np.mean(centered**2, axis=1, dtype=np.float64)))
    levels = 20 * np.log10(np.maximum(1e-5, energy))
    return levels, frames, hop/rate


def _intervals(mask, interval, duration, offset, min_length):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    output = []
    for a, b in zip(edges[::2], edges[1::2]):
        start, end = int(a)*interval, min(duration, int(b)*interval)
        if end-start >= min_length:
            output.append({"start": round(start+offset, 3), "end": round(end+offset, 3)})
    return output


def _candidates(levels, interval, voicing):
    if len(levels) < 12 or float(np.max(levels)) < -62:
        return [], np.zeros(len(levels), dtype=bool), "silent_or_too_short"
    smooth = np.convolve(np.pad(levels, (2, 2), mode="edge"), np.hanning(7)[1:-1]/3, mode="valid")
    floor, strong = (float(v) for v in np.percentile(smooth, [20, 90]))
    peak_level = float(np.max(smooth))
    # Use a near-peak reference for short speeches in long silent clips.
    gate = max(-63, min(floor+10, peak_level-12), peak_level-36)
    present = smooth > gate
    search = max(1, round(.22/interval))
    support = max(1, round(.045/interval))
    voiced = []
    if peak_level-floor < 5:
        return [], present, "low_dynamic_range"
    for i in range(1, len(levels)-1):
        if not present[i] or smooth[i] < max(strong-11, gate+3):
            continue
        if smooth[i] <= smooth[i-1] or smooth[i] < smooth[i+1]:
            continue
        side = smooth[max(0, i-search):min(len(smooth), i+search+1)]
        contrast = float(smooth[i] - np.median(side))
        # Reject sudden isolated clicks and sustained activity with a flat envelope.
        core = levels[max(0, i-support):min(len(levels), i+support+1)]
        if contrast < 2.7 or np.count_nonzero(core > smooth[i]-13) < 6:
            continue
        if max(core) - np.median(core) > 16:
            continue
        nearby = range(max(0, i-2), min(len(smooth), i+3))
        pulse = max(voicing(j) for j in nearby if present[j])
        if pulse < .33:
            continue
        score = min(1.0, .20 + .38*min(1, contrast/12) +
                    .20*min(1, max(0, float(smooth[i])-gate)/26) + .22*min(1, pulse/.65))
        voiced.append((i, score, float(smooth[i]), pulse))
    selected = []
    for item in sorted(voiced, key=lambda a: (-a[1], a[0])):
        if any(abs(item[0]-other[0])*interval < .28 for other in selected):
            continue
        selected.append(item)
    return sorted(selected), present, "analyzed" if selected else "no_reliable_accent"


def analyze(path: Path, offset: float = 0):
    """Return candidate accents in seconds on the target timeline, with heuristic scores."""
    if not math.isfinite(offset):
        raise ValueError("Expected a finite target offset.")
    samples, rate = read_pcm(path)
    duration = len(samples) / rate
    levels, frames, interval = _features(samples, rate)
    peaks, present, status = _candidates(levels, interval, lambda i: periodicity(frames[i], rate))
    return {
        "status": status,
        "duration": round(duration, 3),
        "offset": offset,
        "peaks": [{"time": round(offset+i*interval, 3), "score": round(score, 3),
                   "level_dbfs": round(level, 2), "voicing": round(pulse, 3)}
                  for i, score, level, pulse in peaks],
        "pauses": _intervals(~present, interval, duration, offset, .18),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path, help="Local, isolated voice track in PCM WAV")
    parser.add_argument("--offset", type=float, default=0, help="Target timeline offset in seconds")
    args = parser.parse_args()
    try:
        report = analyze(args.wav, args.offset)
    except (OSError, ValueError, wave.Error, EOFError) as error:
        parser.error(f"{error} Supply an isolated PCM WAV.")
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
