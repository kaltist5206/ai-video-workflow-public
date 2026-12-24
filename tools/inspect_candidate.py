"""Extract actual MP4 frames and independently sample caption onsets after AAC mastering."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import wave
from array import array

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.media import RATE
from workflow.media_tools import executable


def correlate_onset(raw, references, scene, cue, center):
    """Find the original utterance envelope in the final mix at 2 ms resolution."""
    import numpy as np

    with wave.open(str(references / (scene["id"] + ".wav")), "rb") as source:
        source.setpos(round(cue["start"] * RATE))
        snippet = source.readframes(round(min(0.85, cue["end"] - cue["start"]) * RATE))
    step = RATE // 500

    def envelope(pcm):
        x = np.frombuffer(pcm, dtype="<i2").astype(float)
        x = x[: len(x) // step * step].reshape(-1, step)
        return np.log1p(np.sqrt(np.mean(x * x, axis=1)))

    needle = envelope(snippet)
    first = max(0, round((center - 2) * 500))
    window = envelope(raw[first * step * 2 : round((center + 3) * 500) * step * 2])
    if len(needle) < 25 or len(window) < len(needle):
        return None, None
    candidates = np.lib.stride_tricks.sliding_window_view(window, len(needle))
    centered = candidates - candidates.mean(axis=1, keepdims=True)
    needle = needle - needle.mean()
    scores = (centered @ needle) / np.maximum(np.linalg.norm(centered, axis=1) * np.linalg.norm(needle), 1e-9)
    best = int(np.argmax(scores))
    score = round(float(scores[best]), 3)
    return ((first + best) / 500 if score >= 0.9 else None), score


def audit(job, dest, asr_dir=None, references=None):
    dest.mkdir(parents=True, exist_ok=True)
    course = json.loads((job / "course.json").read_text(encoding="utf8"))
    scenes = course["scenes"]
    film = str(job / ("screening.mp4" if (job / "screening.mp4").is_file() else "video.mp4"))
    events = [(s, e) for s in scenes for e in s.get("events", [])]
    if not events:
        raise ValueError("请选择含镜内事件的有声任务。")
    by_role = lambda role: [(s, e) for s, e in events if s["role"] == role]
    focus = [(s, e) for s, e in events if e["kind"] == "field" and len(s.get("fields", [])) >= 3]
    picks = [
        events[0],
        next(((s, e) for s, e in events if e["kind"] == "field"), events[0]),
        (focus or events)[-1],
        (by_role("对照") or events)[-1],
        (by_role("作答") or events)[-1],
        (by_role("揭晓") or events)[0],
    ]
    reveal = next(((s, e) for s, e in by_role("揭晓") if e["kind"] == "reveal"), None)
    if reveal:
        picks[-1] = reveal
    frame_rows = []
    for i, (s, e) in enumerate(picks, 1):
        t = s["start_seconds"] + e["start"] + min(0.35, (e["frames"] - 1) / 25)
        name = f"{i:02}-{s['id']}-{t:.2f}s.png"
        subprocess.run(
            [executable("ffmpeg"), "-v", "error", "-y", "-ss", str(t), "-i", film, "-frames:v", "1", str(dest / name)],
            check=True,
        )
        frame_rows.append(
            dict(
                file=name,
                seconds=round(t, 3),
                scene=s["id"],
                kind=e["kind"],
                target=e.get("anchor") or s["screen"],
            )
        )
    (dest / "frames.json").write_text(json.dumps(frame_rows, indent=2, ensure_ascii=False), encoding="utf8")
    raw = subprocess.check_output(
        [executable("ffmpeg"), "-v", "error", "-i", film, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    )
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    window = RATE // 100
    levels = [max(map(abs, samples[i : i + window]), default=0) for i in range(0, len(samples), window)]
    # Detect rising speech after an actual quiet interval in the decoded final soundtrack.
    starts = [i / 100 for i in range(4, len(levels)) if max(levels[i - 4 : i]) <= 145 and levels[i] > 145]

    def parse_time(v):
        h, m, s = v.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    subs = []
    for block in (job / "subtitles.srt").read_text(encoding="utf8").strip().split("\n\n"):
        _, timecodes, *words = block.splitlines()
        a, b = timecodes.split(" --> ")
        subs.append((parse_time(a), parse_time(b), "".join(words)))
    samples_to_check = [subs[0]]
    field_samples = [
        (s, e) for s, e in events if e["kind"] == "field" and e.get("cue_number") and s["role"] == "观察证据"
    ]
    for s, e in [field_samples[len(field_samples) // 2], field_samples[-1]] if field_samples else []:
        start = s["start_seconds"] + s["cues"][e["cue_number"] - 1]["start"]
        samples_to_check.append(min(subs, key=lambda x: abs(x[0] - start)))
    quiz = by_role("作答")
    if quiz:
        s = quiz[-1][0]
        samples_to_check.append(
            min(subs, key=lambda x: abs(x[0] - s["start_seconds"] - s["cues"][-1]["start"]))
        )
    samples_to_check.append(subs[-1])
    for idx in range(1, len(subs)):
        if len(samples_to_check) >= 5:
            break
        if subs[idx] not in samples_to_check:
            samples_to_check.append(subs[idx])
    rows = []
    for start, end, phrase in samples_to_check:
        onset = min(starts, key=lambda x: abs(x - start)) if starts else None
        quiet_edge = onset if onset is not None and abs(onset - start) <= 0.35 else None
        method = "quiet_edge"
        score = None
        onset = quiet_edge
        reference = references or job
        matches = [(sc, c) for sc in scenes for c in sc["cues"] if c["text"].replace("\n", "") == phrase]
        if matches:
            sc, c = min(matches, key=lambda row: abs(row[0]["start_seconds"] + row[1]["start"] - start))
            if (reference / (sc["id"] + ".wav")).is_file():
                position, score = correlate_onset(raw, reference, sc, c, start)
                if position is not None:
                    onset = position
                    method = "waveform_match"
        transcript = ""
        if asr_dir:
            from workflow.alignment import recognize

            sample = raw[max(0, round((start - 0.07) * RATE)) * 2 : round((end + 0.06) * RATE) * 2]
            transcript = recognize(sample, asr_dir)[0]
        rows.append(
            dict(
                subtitle=start,
                observed=onset,
                delta=round(onset - start, 3) if onset is not None else None,
                method=method,
                waveform_correlation=score,
                quiet_edge=quiet_edge,
                text=phrase,
                asr=transcript,
            )
        )
    pauses = []
    for scene, event in events:
        if event["kind"] != "think":
            continue
        a = scene["start_seconds"] + event["start"]
        b = a + event["frames"] / 25
        peak = max(map(abs, samples[round((a + 0.05) * RATE) : round((b - 0.05) * RATE)]), default=0)
        leaking = [text for start, end, text in subs if end > a + 0.001 and start < b - 0.001]
        pauses.append(
            dict(
                start=round(a, 3),
                end=round(b, 3),
                peak_dbfs=round(20 * math.log10(peak / 32768), 2) if peak else None,
                decoded_inner_peak_pcm=peak,
                overlapping_subtitles=leaking,
            )
        )
    (dest / "audio-audit.json").write_text(
        json.dumps(
            dict(
                caption_samples=rows,
                answer_pauses=pauses,
                method="匹配原始短句起音后的能量包络与最终 AAC 波形；记录可辨认的静音边界。另用 ASR 转写抽查片段，发音需真人复听。",
            ),
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--asr-dir")
    parser.add_argument("--references", type=Path, help="含原始逐镜 WAV 的运行目录，用于波形比对（需 NumPy）")
    args = parser.parse_args()
    audit(args.job, args.destination, args.asr_dir, args.references)
