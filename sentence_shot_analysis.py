import argparse
import json
import re
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel


TERMINAL = re.compile(r"[.!?…]+[\"'”’)]*$")


def sentence_ranges(words, pause=0.65, max_duration=12.0):
    sentences = []
    current = []
    for i, word in enumerate(words):
        current.append(word)
        gap = words[i + 1]["start"] - word["end"] if i + 1 < len(words) else 999.0
        duration = word["end"] - current[0]["start"]
        if TERMINAL.search(word["word"].strip()) or gap >= pause or duration >= max_duration:
            sentences.append({
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "text": "".join(x["word"] for x in current).strip(),
            })
            current = []
    return [s for s in sentences if s["end"] - s["start"] >= 1.0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video", type=Path)
    p.add_argument("mapping", type=Path)
    p.add_argument("--output", type=Path, default=Path("sentence_shot_results.json"))
    args = p.parse_args()

    model = WhisperModel("Systran/faster-whisper-small", device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        str(args.video), language="vi", beam_size=3, vad_filter=True,
        word_timestamps=True, condition_on_previous_text=True,
    )
    words = []
    for segment in segments:
        if segment.words:
            words.extend({"start": w.start, "end": w.end, "word": w.word} for w in segment.words)
    sentences = sentence_ranges(words)

    mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
    samples = mapping["sample_mapping"]
    # A source discontinuity is an edit when two confidently matched adjacent
    # frames do not continue at roughly normal playback speed.
    cuts = []
    for a, b in zip(samples, samples[1:]):
        delta = b["original"] - a["original"]
        if min(a["score"], b["score"]) >= 0.75 and (delta < -0.25 or delta > 2.25):
            cuts.append(b["recap"])

    for sentence in sentences:
        sentence["duration"] = sentence["end"] - sentence["start"]
        sentence["shots"] = 1 + sum(sentence["start"] < c < sentence["end"] for c in cuts)

    good = [s for s in sentences if 1.5 <= s["duration"] <= 12.0]
    result = {
        "language": info.language,
        "sentence_count": len(good),
        "cut_count": len(cuts),
        "shot_percentiles": {str(q): float(np.percentile([s["shots"] for s in good], q)) for q in [10, 25, 50, 75, 90]},
        "duration_percentiles": {str(q): float(np.percentile([s["duration"] for s in good], q)) for q in [10, 25, 50, 75, 90]},
        "mean_shots": float(np.mean([s["shots"] for s in good])),
        "mean_duration": float(np.mean([s["duration"] for s in good])),
        "shot_counts": {str(n): sum(s["shots"] == n for s in good) for n in range(1, 11)},
        "sentences": good,
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "sentences"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
