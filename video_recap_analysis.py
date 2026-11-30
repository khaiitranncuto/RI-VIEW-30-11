import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np


def probe(path: Path) -> dict:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path)
    ], text=True, encoding="utf-8")
    return json.loads(out)


def fingerprints(path: Path, step: float, cache: Path, flip_horizontal=False):
    if cache.exists():
        data = np.load(cache)
        return data["times"], data["features"], data["diffs"]

    times, features, small_frames = [], [], []
    width, height = 32, 18
    frame_bytes = width * height * 3
    vf = (
        f"fps={1.0 / step},"
        "crop=trunc(iw*0.86/2)*2:trunc(ih*0.86/2)*2:trunc(iw*0.07/2)*2:trunc(ih*0.07/2)*2,"
        f"scale={width}:{height}"
    )
    proc = subprocess.Popen([
        "ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", vf,
        "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"
    ], stdout=subprocess.PIPE)
    sample_no = 0
    while True:
        raw = proc.stdout.read(frame_bytes)
        if len(raw) != frame_bytes:
            break
        small = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3)
        if flip_horizontal:
            small = np.ascontiguousarray(small[:, ::-1])
        lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
        # Normalize luminance and preserve lower-weight chroma information.
        lum = lab[:, :, 0]
        lum = (lum - lum.mean()) / (lum.std() + 1e-5)
        ab = (lab[:, :, 1:] - 128.0) / 64.0
        feat = np.concatenate([lum.ravel(), .35 * ab.ravel()])
        feat /= np.linalg.norm(feat) + 1e-8
        gray = cv2.resize(lum, (16, 9), interpolation=cv2.INTER_AREA)
        times.append(sample_no * step)
        features.append(feat)
        small_frames.append(gray)
        sample_no += 1
        if sample_no and sample_no % 5000 == 0:
            print(f"decoded {cache.stem}: {sample_no} samples", flush=True)
    proc.stdout.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {path}")
    times = np.asarray(times, np.float32)
    features = np.asarray(features, np.float32)
    sf = np.asarray(small_frames, np.float32)
    diffs = np.zeros(len(sf), np.float32)
    if len(sf) > 1:
        diffs[1:] = np.mean(np.abs(sf[1:] - sf[:-1]), axis=(1, 2))
    np.savez_compressed(cache, times=times, features=features, diffs=diffs)
    return times, features, diffs


def top_matches(query, reference, k=5, batch=128):
    all_idx, all_scores = [], []
    for start in range(0, len(query), batch):
        scores = query[start:start + batch] @ reference.T
        idx = np.argpartition(scores, -k, axis=1)[:, -k:]
        vals = np.take_along_axis(scores, idx, axis=1)
        order = np.argsort(vals, axis=1)[:, ::-1]
        all_idx.append(np.take_along_axis(idx, order, axis=1))
        all_scores.append(np.take_along_axis(vals, order, axis=1))
    return np.vstack(all_idx), np.vstack(all_scores)


def choose_temporally(idx, scores, original_times, step):
    chosen = idx[:, 0].copy()
    chosen_scores = scores[:, 0].copy()
    # Prefer a nearly continuous candidate when it is almost as visually good.
    for i in range(1, len(chosen)):
        expected = original_times[chosen[i - 1]] + step
        cand_t = original_times[idx[i]]
        plausible = np.abs(cand_t - expected) <= max(1.1, step * 2.5)
        if np.any(plausible):
            candidates = np.where(plausible)[0]
            j = candidates[np.argmax(scores[i, candidates])]
            if scores[i, j] >= scores[i, 0] - 0.035:
                chosen[i] = idx[i, j]
                chosen_scores[i] = scores[i, j]
    return chosen, chosen_scores


def runs(recap_t, original_t, score, step, min_score):
    valid = score >= min_score
    out = []
    start = None
    for i in range(len(recap_t)):
        if not valid[i]:
            if start is not None:
                out.append((start, i - 1))
                start = None
            continue
        if start is None:
            start = i
        elif i > 0:
            delta = original_t[i] - original_t[i - 1]
            # Same retained excerpt: forward playback, allowing modest speed edits.
            if delta < -0.25 or delta > max(2.25, step * 4.5):
                out.append((start, i - 1))
                start = i
    if start is not None:
        out.append((start, len(recap_t) - 1))

    records = []
    for a, b in out:
        duration = recap_t[b] - recap_t[a] + step
        if duration < step * 2:
            continue
        x, y = recap_t[a:b + 1], original_t[a:b + 1]
        slope = float(np.polyfit(x, y, 1)[0]) if len(x) >= 2 else 1.0
        records.append({
            "recap_start": float(x[0]), "recap_end": float(x[-1] + step),
            "recap_duration": float(duration),
            "original_start": float(y[0]), "original_end": float(y[-1] + step),
            "original_span": float(y[-1] - y[0] + step),
            "speed_ratio": slope,
            "mean_score": float(np.mean(score[a:b + 1])),
            "samples": int(b - a + 1),
        })
    for i, record in enumerate(records):
        if i == 0:
            record["skip_before"] = None
        else:
            record["skip_before"] = record["original_start"] - records[i - 1]["original_end"]
    return records


def main():
    p = argparse.ArgumentParser()
    p.add_argument("recap", type=Path)
    p.add_argument("original", type=Path)
    p.add_argument("--step", type=float, default=.5)
    p.add_argument("--min-score", type=float, default=.68)
    p.add_argument("--output", type=Path, default=Path("video_analysis_results.json"))
    args = p.parse_args()
    cache_dir = Path(".video_analysis_cache")
    cache_dir.mkdir(exist_ok=True)
    rt, rf, rd = fingerprints(args.recap, args.step, cache_dir / "recap_flipped.npz", flip_horizontal=True)
    ot, of, od = fingerprints(args.original, args.step, cache_dir / "original.npz")
    print(f"matching {len(rt)} recap samples to {len(ot)} original samples", flush=True)
    idx, scores = top_matches(rf, of)
    chosen, chosen_scores = choose_temporally(idx, scores, ot, args.step)
    mapped = ot[chosen]
    records = runs(rt, mapped, chosen_scores, args.step, args.min_score)
    result = {
        "recap_duration": float(probe(args.recap)["format"]["duration"]),
        "original_duration": float(probe(args.original)["format"]["duration"]),
        "sample_step": args.step,
        "min_score": args.min_score,
        "score_percentiles": {str(q): float(np.percentile(chosen_scores, q)) for q in [5, 10, 25, 50, 75, 90, 95]},
        "scene_diff_percentiles_recap": {str(q): float(np.percentile(rd, q)) for q in [50, 75, 90, 95, 97, 99]},
        "runs": records,
        "sample_mapping": [
            {"recap": float(r), "original": float(o), "score": float(s)}
            for r, o, s in zip(rt, mapped, chosen_scores)
        ],
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.output} with {len(records)} retained runs", flush=True)


if __name__ == "__main__":
    main()
