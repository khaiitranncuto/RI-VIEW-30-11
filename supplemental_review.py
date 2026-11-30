"""Bounded scheduling and compact context for supplemental video requests."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
import json
import re


def verify_json_repair(original, repaired):
    """Accept punctuation repairs only when scalar tokens remain identical."""
    pattern = r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null'
    def scalars(text):
        return [json.loads(match.group(), strict=False) for match in re.finditer(pattern, text)]
    if scalars(original) != scalars(json.dumps(repaired, ensure_ascii=False)):
        raise ValueError('SUPPLEMENT_JSON_REPAIR_CHANGED_CONTENT')


def merge_review_jobs(jobs, covered=(), max_seconds=60):
    """Subtract cached source intervals, merge overlaps, then bound clip length."""
    grouped = {}
    for index, start, end, required in jobs:
        remaining = [(float(start), float(end))]
        for left, right in covered:
            remaining = [(a, b) for low, high in remaining
                         for a, b in ((low, min(high, left)), (max(low, right), high))
                         if b - a > .05]
        grouped.setdefault(index, []).extend((a, b, required) for a, b in remaining)
    merged = []
    for index, spans in grouped.items():
        runs = []
        for start, end, required in sorted(spans):
            if runs and start <= runs[-1][1] + .001:
                left, right, old_required = runs[-1]
                runs[-1] = (left, max(right, end), old_required or required)
            else:
                runs.append((start, end, required))
        for start, end, required in runs:
            while end - start > .05:
                stop = min(end, start + max_seconds)
                merged.append((index, start, stop, required))
                start = stop
    # Neighboring source clips overlap. Assign each shared interval once.
    result, owned = [], list(covered)
    for job in sorted(merged, key=lambda row: (not row[3], row[1], row[0])):
        pieces = [(job[1], job[2])]
        for left, right in owned:
            pieces = [(a, b) for low, high in pieces
                      for a, b in ((low, min(high, left)), (max(low, right), high))
                      if b - a > .05]
        for left, right in pieces:
            result.append((job[0], left, right, job[3]))
            owned.append((left, right))
    return result


def bounded_reviews(jobs, prepare, fetch, workers=2):
    """Prepare snapshots on the caller thread and keep at most two requests active."""
    queue = deque()
    iterator = iter(jobs)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        def fill():
            while len(queue) < workers:
                try:
                    job = next(iterator)
                except StopIteration:
                    break
                prepared = prepare(job)
                queue.append((job, executor.submit(fetch, job, prepared)))
        fill()
        while queue:
            job, future = queue.popleft()
            try:
                value, error = future.result(), None
            except Exception as exc:
                value, error = None, exc
            yield job, value, error
            fill()


def compact_review_context(chunk, coverage, start, end, transcript):
    """Retain local identities and action facts without repeating whole registries."""
    characters = [{key: row[key] for key in (
        'id', 'canonical_id', 'name', 'alias', 'visual_signature', 'stable_features')
        if key in row} for row in chunk.get('characters') or []]
    known = [dict(situation_id=event.get('situation_id'), context=event.get('scene_context'),
                  observations=[fact['text'][:300] for fact in event.get('grounded_facts') or []])
             for event in chunk['events']
             if event['start_seconds'] < end and event['end_seconds'] > start]
    return dict(characters=characters, known_observations=known,
                main_story_milestones=[
                    {key: row[key] for key in ('beat_id', 'summary', 'priority', 'gaps') if key in row}
                    for row in coverage['milestones']
                    if row['priority'] != 'low' and row['start_seconds'] < end and row['end_seconds'] > start],
                plot_gaps=[row for row in chunk.get('plot_gaps') or []
                           if not row.get('shot_ids') or any(
                               str(sid).startswith('SHOT_') and str(sid)[5:].isdigit()
                               and start <= (int(str(sid)[5:]) - 1) * 6 < end
                               for sid in row['shot_ids'])],
                transcript=transcript)
