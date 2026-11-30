"""Read-only inventory and adaptive review windows for source observations."""
import math


def detail_review_record(window, previous=None, *, status, new_facts=0, error=None):
    """Persist attempts independently from successfully reviewed intervals."""
    return dict(start_seconds=float(window['start_seconds']), end_seconds=float(window['end_seconds']),
                status=status, attempts=int((previous or {}).get('attempts', 0)) + 1,
                new_facts=max(0, int(new_facts)), error=str(error) if error else None)


def detail_stop_reason(current, required, stagnant, failures):
    if failures >= 3:
        return 'consecutive_failures'
    if stagnant >= 6 and current >= required:
        return 'reserve_stalled'
    return None


def inventory(chunks):
    events = [e for c in chunks for e in c.get('events') or []]
    facts = [f for e in events for f in e.get('grounded_facts') or []]
    return dict(events=len(events), facts=len(facts),
                source_shots=len({s for f in facts for s in f.get('shot_ids') or []}))


def priority_story_beat(beat):
    return (beat.get('detail_level') == 'detailed' or beat.get('importance') == 'critical'
            or beat.get('story_role') == 'climax' or beat.get('is_final_action')
            or beat.get('narrative_function') in {'turning_point', 'reversal', 'climax'})


def priority_story_ranges(beat):
    regions = [region for region in beat.get('visual_regions') or []
               if region.get('priority') in ('action', 'story')]
    return regions or ([beat] if priority_story_beat(beat) else [])


def observation_targets(boundaries, outline, sentence_target):
    """Budget each clip's non-overlapping core with reserve for fact filtering."""
    beats = (outline or {}).get('story_beats') or []
    regions = [region for beat in beats for region in priority_story_ranges(beat)]
    weights = []
    for start, end in zip(boundaries, boundaries[1:]):
        important = max((max(0, min(end, beat['end_seconds']) - max(start, beat['start_seconds']))
                         for beat in regions), default=0)
        beat_starts = sum(start <= beat['start_seconds'] < end for beat in beats)
        weights.append(end - start + 2 * important + min(end - start, 30 * beat_starts))
    total_weight = sum(weights)
    return [(max(1, math.ceil(sentence_target * weight / total_weight)),
             max(3, math.ceil(sentence_target * 2 * weight / total_weight)))
            for weight in weights]


def editorial_questions(outline, start, end, earlier_chunks=()):
    """Carry unresolved questions into a scheduled clip only while its beat overlaps."""
    answered = {
        question for chunk in earlier_chunks
        for event in chunk.get('events') or []
        for fact in event.get('grounded_facts') or []
        for question in fact.get('answered_question_ids') or []
    }
    questions = {}
    for beat in (outline or {}).get('story_beats') or []:
        if beat['start_seconds'] >= end or beat['end_seconds'] <= start:
            continue
        for index, question in enumerate(beat.get('verification_questions') or [], 1):
            question_id = f"{beat['beat_id']}Q{index}"
            if question_id not in answered:
                questions[question_id] = question
    return questions


def detail_windows(chunks, duration, target, limit=None, seconds=60, reviewed=None,
                   prefer_story=False, outline=None, require_editorial_gap=False):
    """Return sparse unreviewed intervals, favoring key story beats when supplied.

    The primary 2-FPS pass is independent from recap duration.  This scheduler
    is only a recovery mechanism when that pass compressed a long interval too
    aggressively.  It may cover the whole film; it never fabricates facts.
    """
    if inventory(chunks)['facts'] >= target:
        return []
    reviewed = {
        (round(float(row[0]), 3), round(float(row[1]), 3))
        for row in (reviewed or []) if isinstance(row, (list, tuple)) and len(row) == 2
    }
    beats = (outline or {}).get('story_beats') or []
    essential_beats = [
        beat for beat in beats
        if beat.get('importance') != 'support' or priority_story_beat(beat)
    ] if require_editorial_gap else []
    open_questions = editorial_questions({'story_beats': essential_beats}, 0, duration, chunks)
    essential_by_id = {beat.get('beat_id'): beat for beat in essential_beats}
    reported_gaps = [
        (max(chunk['start_seconds'], beat['start_seconds']),
         min(chunk['end_seconds'], beat['end_seconds']), gap['reason'])
        for chunk in chunks for gap in chunk.get('plot_gaps') or []
        if gap.get('reason') and (beat := essential_by_id.get(gap.get('beat_id')))
    ]
    story_events = sorted(
        [e for chunk in chunks for e in chunk.get('events') or []
         if e.get('grounded_facts')],
        key=lambda e: float(e['start_seconds']),
    ) if prefer_story else []
    turning_points = []
    covered_until = 0
    for event in story_events:
        start = float(event['start_seconds'])
        if covered_until and start - covered_until >= 18 and event.get('story_role') in ('resolution', 'ending'):
            turning_points.append((covered_until, start))
        covered_until = max(covered_until, float(event['end_seconds']))
    candidates = []
    for start in range(0, math.ceil(duration), seconds):
        end = min(duration, start + seconds)
        if end - start < 5:
            continue
        key = (round(float(start), 3), round(float(end), 3))
        if key in reviewed:
            continue
        events = [e for c in chunks for e in c.get('events') or []
                  if float(e.get('start_seconds', 0)) < end
                  and float(e.get('end_seconds', 0)) > start]
        facts = {f.get('fact_id') for e in events for f in e.get('grounded_facts') or []}
        identity_conflict = prefer_story and any(
            f.get('identity_conflict') for e in events for f in e.get('grounded_facts') or [])
        important = any(beat['start_seconds'] < end and beat['end_seconds'] > start
                        and (beat.get('story_role') in ('climax', 'resolution')
                             or beat.get('importance') == 'critical') for beat in beats)
        transition_gap = max(
            (right - left for left, right in turning_points
             if min(end, right) - max(start, left) >= 12),
            default=0,
        )
        question = next((
            open_questions[qid] for beat in essential_beats
            if beat['start_seconds'] < end and beat['end_seconds'] > start
            for qid in (f"{beat.get('beat_id')}Q{i}" for i in range(1, 4))
            if qid in open_questions
        ), None)
        if not question:
            question = next((reason for left, right, reason in reported_gaps
                             if max(left, start) < min(right, end)), None)
        if require_editorial_gap and not (identity_conflict or transition_gap or question):
            continue
        priority = (
            not identity_conflict,
            -transition_gap,
            prefer_story and not events and not important,
            len(facts) - (2 if important else 0),
            start,
        )
        window = dict(start_seconds=start, end_seconds=end,
                                          known_fact_count=len(facts),
                                          reason=('conflicting_source_identity' if identity_conflict else
                                                  'possible_missing_resolution' if transition_gap else
                                                  'sparse_story_details' if events
                                                  else 'missing_story_observations'))
        if question:
            window['summary'] = question
        candidates.append((priority, window))
    ordered = [window for _, window in sorted(candidates, key=lambda candidate: candidate[0])]
    return ordered if limit is None else ordered[:max(0, int(limit))]
