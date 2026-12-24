"""Approximate local audio review. Mix float PCM and report possible listening issues."""
import math
import re
import shutil
import subprocess
from pathlib import Path

SAMPLE_RATE = 24000
LOCAL_FORMATS = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus",
                 ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".wma", ".aiff"}


def local_media(value, root):
    text = re.sub(r"^##_draftpath_placeholder_[^/]+_##(?=/)", lambda _: root.as_posix(),
                  value.replace("\\", "/"))
    if "://" in text or text.startswith("//") or ".." in Path(text).parts:
        return None
    path = (root / text).resolve()
    return path if path.suffix.lower() in LOCAL_FORMATS and path.is_file() else None


def tempo(speed):
    filters = []
    while speed < 0.5:
        filters.append("atempo=0.5")
        speed *= 2
    while speed > 2:
        filters.append("atempo=2")
        speed /= 2
    if speed != 1:
        filters.append(f"atempo={speed:.8g}")
    return filters


def interval_runs(mask, block, start, duration, minimum):
    changes = [i for i, (a, b) in enumerate(zip([False, *mask], [*mask, False])) if a != b]
    runs = []
    for a, b in zip(changes[::2], changes[1::2]):
        lo, hi = a * block / SAMPLE_RATE, min(duration, b * block / SAMPLE_RATE)
        if hi - lo >= minimum:
            runs.append({"start": round(start + lo, 3), "end": round(start + hi, 3)})
    return runs


def dbfs(value):
    return round(20 * math.log10(value), 2) if value > 0 else None


def mix(doc, root: Path, out: Path, start: float, duration: float, model=None):
    """Mix a local timeline interval. Values start/duration are in seconds."""
    result = {"warnings": [], "issues": [], "rendered_clips": 0}
    warnings = {}

    def note(message):
        warnings[message] = warnings.get(message, 0) + 1

    ffmpeg = shutil.which("ffmpeg")
    try:
        import numpy as np
    except ImportError:
        result["warnings"].append("音频预览需要 NumPy。")
        return result
    if not ffmpeg:
        result["warnings"].append("音频预览需要 FFmpeg。")
        return result
    if not (math.isfinite(start) and math.isfinite(duration) and start >= 0 and
            0 < duration <= 120 and start + duration <= doc["duration"] / 1e6 + 0.001):
        raise ValueError("Choose a local audio preview interval of 0–120 seconds within the timeline")
    outfile = out / "mix.wav"
    if outfile.exists():
        raise FileExistsError(outfile)
    output = np.zeros((round(duration * SAMPLE_RATE), 2), dtype=np.float32)
    material_sets = doc["materials"]
    sources = {m["id"]: m for k in ("videos", "audios") for m in material_sets.get(k, [])}
    groups = {m["id"]: k for k, group in material_sets.items() if isinstance(group, list)
              for m in group if isinstance(m, dict) and m.get("id")}
    materials = {m["id"]: m for k in ("audio_fades", "speeds", "vocal_separations")
                 for m in material_sets.get(k, [])}
    boundaries = set()
    for track in doc["tracks"]:
        if track["type"] not in {"audio", "video", "mixed"} or track.get("mute"):
            continue
        for segment in track["segments"]:
            target = segment["target_timerange"]
            segment_start = target["start"] / 1e6
            length = target["duration"] / 1e6
            lo, hi = max(start, segment_start), min(start + duration, segment_start + length)
            gain = segment.get("volume", 1)
            if lo >= hi or gain == 0 or segment.get("mute") or segment.get("visible") is False:
                continue
            if not isinstance(gain, (float, int)) or not math.isfinite(gain) or not 0 < gain <= 100:
                note("有片段音量数值无法模拟。")
                continue
            mid = segment["material_id"]
            refs = segment.get("extra_material_refs", [])
            if groups.get(mid) == "drafts" or any(groups.get(ref) == "drafts" for ref in refs):
                note("复合片段内的音轨未展开。")
                continue
            if track["type"] == "mixed" and mid not in sources:
                continue
            mat = sources.get(mid, {})
            if mat.get("type") == "photo" or mat.get("has_audio") is False:
                continue
            path = local_media(mat.get("path") or "", root)
            if not path:
                note("有片段缺少可读取的本地音频源。")
                continue
            linked = {groups.get(ref): materials.get(ref, {}) for ref in refs
                      if ref in groups and ref in materials}
            speed_mat = linked.get("speeds", {})
            speed = speed_mat.get("speed", segment.get("speed", 1))
            if (segment.get("reverse") or speed_mat.get("curve_speed") or
                    not isinstance(speed, (int, float)) or not 0.05 <= speed <= 20):
                note("有倒放或非常速片段未参与混音。")
                continue
            source = segment.get("source_timerange")
            if not source or abs(source["duration"] / 1e6 - length * speed) > .05:
                note("有片段的源区间与目标速度不一致，未参与混音。")
                continue
            if linked.get("vocal_separations", {}).get("production_path"):
                note("未模拟人声处理，使用同段源音频。")
            if any("volume" in str(k.get("property_type", "")).lower()
                   for k in segment.get("common_keyframes", [])):
                note("有音量关键帧按基础音量近似。")
            if speed != 1:
                note("有变速音频采用 FFmpeg 保持音高处理。")
            source_from = source["start"] / 1e6 + (lo - segment_start) * speed
            cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                   "-protocol_whitelist", "file,pipe", "-ss", f"{source_from:.6f}",
                   "-t", f"{(hi-lo)*speed:.6f}", "-i", str(path), "-map", "0:a:0"]
            filters = tempo(speed)
            if filters:
                cmd.extend(["-af", ",".join(filters)])
            cmd.extend(["-ac", "2", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"])
            try:
                run = subprocess.run(cmd, capture_output=True, timeout=45, check=False)
            except (OSError, subprocess.TimeoutExpired):
                note("有媒体音轨提取超时或失败。")
                continue
            if run.returncode:
                error = run.stderr.decode("utf-8", errors="replace")
                if "matches no streams" not in error:
                    note("有媒体音轨解码失败。")
                elif track["type"] == "audio":
                    note("有音频轨素材未找到音频流。")
                continue
            a = round((lo - start) * SAMPLE_RATE)
            b = min(len(output), round((hi - start) * SAMPLE_RATE))
            samples = np.frombuffer(run.stdout, dtype="<f4").reshape(-1, 2)[:b-a]
            if not len(samples):
                continue
            fade = linked.get("audio_fades", {})
            t = (lo - segment_start) + np.arange(len(samples)) / SAMPLE_RATE
            envelope = np.full(len(samples), gain, dtype=np.float32)
            if fade.get("fade_in_duration", 0) > 0:
                envelope *= np.clip(t / (fade["fade_in_duration"] / 1e6), 0, 1)
            if fade.get("fade_out_duration", 0) > 0:
                envelope *= np.clip((length - t) / (fade["fade_out_duration"] / 1e6), 0, 1)
            output[a:a+len(samples)] += samples * envelope[:, None]
            result["rendered_clips"] += 1
            boundaries.update((a, b))

    result["warnings"] = [f"{message}（{count} 处）" for message, count in warnings.items()]
    if not result["rendered_clips"]:
        result["warnings"].append("区间内无可模拟的非静音片段。")
        return result

    block = SAMPLE_RATE // 10
    level = np.abs(output)
    peak = float(level.max())
    clipped = int(np.count_nonzero(level >= 1))
    result.update(peak_dbfs=dbfs(peak), rms_dbfs=dbfs(float(np.sqrt(np.mean(output**2)))),
                  clipped_channel_samples=clipped, clipping_fraction=round(clipped/output.size, 6))
    clipped_samples = np.flatnonzero(np.any(level >= 1, axis=1))
    if clipped:
        result["issues"].append({"kind": "clipping", "peak_dbfs": result["peak_dbfs"],
                                 "first": round(start + int(clipped_samples[0]) / SAMPLE_RATE, 3)})
    blocks = [output[i:i+block] for i in range(0, len(output), block)]
    quiet = [float(np.sqrt(np.mean(x**2))) < 10**(-55/20) for x in blocks]
    for interval in interval_runs(quiet, block, start, duration, .5):
        result["issues"].append({"kind": "quiet_interval", **interval})
    for edge in sorted(boundaries):
        if edge < block or edge+block > len(output):
            continue
        left, right = (float(np.sqrt(np.mean(x**2)))
                       for x in (output[edge-block:edge], output[edge:edge+block]))
        jump = 20 * math.log10(max(left, right, .0001) / max(min(left, right), .0001))
        if jump > 18 and max(left, right) > .025:
            result["issues"].append({"kind": "level_jump", "time": round(start+edge/SAMPLE_RATE, 3),
                                     "abs_db": round(jump, 1)})
    pcm = (np.clip(output, -1, 1)*32767).astype("<i2")
    import wave
    with outfile.open("xb") as file, wave.open(file, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    result["file"] = outfile.name

    if model:
        try:
            from faster_whisper import WhisperModel
            local = Path(model).resolve(strict=True)
            if not (local.is_dir() and (local/"model.bin").is_file()
                    and (local/"tokenizer.json").is_file()):
                raise ValueError("需要已安装的本地模型和 tokenizer.json")
            engine = WhisperModel(str(local), device="cpu", compute_type="int8", local_files_only=True)
            spans, _ = engine.transcribe(str(outfile), vad_filter=True)
            result["speech"] = [{"start": round(start+s.start, 3),
                                 "end": round(start+s.end, 3), "text": s.text.strip()} for s in spans]
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            result["warnings"].append(f"本地语音识别不可用（{type(error).__name__}）。")
    return result
