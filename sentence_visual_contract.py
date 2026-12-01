"""Export gate for exact sentence targets and per-sentence source coverage."""
import math
import os

from narrative_contract import sentence_texts
from semantic_visuals import seconds
from source_grounded_writer import is_source_grounded


def inspect_sentence_visual_contract(payload, target, duration=None, *, require_audit=True,
                                     source_path=None, source_catalog=None, allow_visual_fallback=False,
                                     minimum_direct_ratio=None):
    issues, sentences_report, warnings = [], [], []
    if source_path is not None and not os.path.isfile(source_path):
        issues.append({'code': 'SOURCE_VIDEO_MISSING'})
    scenes = [s for p in payload.get('parts') or [] for s in p.get('scenes') or []]
    from narration_novelty import duplicate_sentences
    issues.extend(duplicate_sentences(scenes))
    total = 0
    for scene in scenes:
        sid = scene.get('scene_id') or scene.get('event_id')
        fallback = scene.get('visual_fallback')
        content_errors = list(scene.get('visual_alignment_errors') or [])
        if isinstance(fallback, dict):
            content_errors.extend(fallback.get('reasons') or [])
        if any('duplicate_narration:' in str(error) for error in content_errors):
            issues.append(dict(code='DUPLICATE_NARRATION', scene_id=sid))
        if any('transition_state_conflict:' in str(error) or 'transition_bridge_missing:' in str(error)
               for error in content_errors):
            issues.append(dict(code='NARRATION_FLOW_CONFLICT', scene_id=sid))
        proofs = scene.get('sentence_proofs') or []
        unit_mode = bool(scene.get('narration_unit_version'))
        texts = [p.get('text', '') for p in proofs] if unit_mode else sentence_texts(scene.get('tts') or '')
        if unit_mode:
            if ' '.join(texts) != scene.get('tts'):
                issues.append(dict(code='NARRATION_UNIT_TEXT_MISMATCH', scene_id=sid))
            expected_ids = [u.get('unit_id') for u in scene.get('sentence_slots') or []]
            if not expected_ids or [p.get('unit_id') for p in proofs] != expected_ids:
                issues.append(dict(code='NARRATION_UNIT_IDS_INVALID', scene_id=sid))
        total += len(texts)
        if len(texts) != scene.get('sentence_quota', len(texts)) or len(proofs) != len(texts):
            issues.append(dict(code='SENTENCE_PROOF_COUNT_MISMATCH', scene_id=sid))
        if not is_source_grounded(scene):
            issues.append(dict(code='SOURCE_SIGNATURE_INVALID', scene_id=sid))
        if scene.get('visual_fallback') or scene.get('visual_selection_pending') or scene.get('visual_alignment_errors'):
            issues.append(dict(code='UNVERIFIED_VISUAL', scene_id=sid))
        if require_audit and (scene.get('grounding_audit_passed') is not True
                              or scene.get('grounding_audit_pending') or not scene.get('grounded_plan_locked')):
            issues.append(dict(code='CONTENT_AUDIT_NOT_PASSED', scene_id=sid))
        facts = {f.get('fact_id'): f for f in scene.get('observed_facts') or []}
        visuals = {v.get('visual_id'): v for v in scene.get('locked_visual_shots') or []}
        previous = -1.
        for index, text in enumerate(texts):
            errors = []
            proof = proofs[index] if index < len(proofs) and isinstance(proofs[index], dict) else {}
            visual = visuals.get(proof.get('visual_id'))
            if unit_mode:
                selected_ids = proof.get('visual_ids') or []
                selected = [visuals.get(vid) for vid in selected_ids]
                if not selected or any(v is None for v in selected):
                    errors.append('SENTENCE_VISUAL_MISSING')
                else:
                    available = {shot for v in selected for shot in v.get('shot_ids') or []}
                    if not set(proof.get('shot_ids') or []) <= available:
                        errors.append('NARRATION_UNIT_SHOTS_MISSING')
                    for v in selected:
                        try:
                            a, b = float(v['start_seconds']), float(v['end_seconds'])
                            if not math.isfinite(a + b) or not 0 <= a < b or (duration is not None and b > duration + .05):
                                raise ValueError()
                            if source_catalog is not None:
                                owned = [source_catalog[s] for s in v['shot_ids']]
                                if a < min(s['start_seconds'] for s in owned) - .05 or b > max(s['end_seconds'] for s in owned) + .05:
                                    raise ValueError()
                        except (ValueError, TypeError, KeyError):
                            errors.append('SOURCE_WINDOW_INVALID')
            ids = proof.get('fact_ids')
            if proof.get('text') != text:
                errors.append('SENTENCE_PROOF_TEXT_MISMATCH')
            if not isinstance(ids, list) or not ids or any(not isinstance(fid, str) or fid not in facts for fid in ids):
                errors.append('SENTENCE_FACT_INVALID')
                ids = []
            elif any(facts[fid].get('status', 'confirmed') != 'confirmed' for fid in ids):
                errors.append('UNCONFIRMED_FACT')
            if not visual:
                errors.append('SENTENCE_VISUAL_MISSING')
            else:
                start = end = None
                try:
                    start, end = float(visual['start_seconds']), float(visual['end_seconds'])
                    if not math.isfinite(start + end) or not 0 <= start < end or (duration is not None and end > duration + .05):
                        raise ValueError()
                    if start < previous:
                        errors.append('SOURCE_ORDER_INVALID')
                    previous = start
                except (KeyError, TypeError, ValueError, OverflowError):
                    errors.append('SOURCE_WINDOW_INVALID')
                shots = set(visual.get('shot_ids') or ([visual['shot_id']] if visual.get('shot_id') else []))
                if not shots:
                    errors.append('SOURCE_SHOT_ID_MISSING')
                if source_catalog is not None:
                    if any(shot not in source_catalog for shot in shots):
                        errors.append('SOURCE_SHOT_UNKNOWN')
                    elif shots and start is not None and end is not None and math.isfinite(start + end):
                        try:
                            windows = sorted((float(source_catalog[shot]['start_seconds']),
                                              float(source_catalog[shot]['end_seconds'])) for shot in shots)
                            cursor = start
                            for a, b in windows:
                                if a > cursor + .05:
                                    break
                                if b > cursor:
                                    cursor = b
                            if start < windows[0][0] - .05 or cursor < end - .05:
                                errors.append('SOURCE_WINDOW_DOES_NOT_MATCH_SHOT_IDS')
                        except (KeyError, TypeError, ValueError):
                            errors.append('SOURCE_WINDOW_DOES_NOT_MATCH_SHOT_IDS')
                cited = {shot for fid in ids for shot in facts[fid].get('shot_ids') or []}
                kind = proof.get('evidence_kind')
                if kind == 'visual' and not shots & cited:
                    errors.append('SENTENCE_VISUAL_UNRELATED')
                if kind == 'visual' and any(facts[fid].get('evidence_kind', 'visual') != 'visual' for fid in ids):
                    errors.append('EVIDENCE_KIND_INVALID')
                if kind == 'dialogue':
                    if not any(facts[fid].get('evidence_kind') == 'dialogue' and facts[fid].get('spoken_text') for fid in ids):
                        errors.append('DIALOGUE_CONTEXT_IS_NOT_VISUAL_EVIDENCE')
                elif kind != 'visual':
                    errors.append('EVIDENCE_KIND_INVALID')
            record = dict(scene_id=sid, sentence=index + 1, visual_id=proof.get('visual_id'),
                          fact_ids=ids, passed=not errors, issues=errors,
                          direct=not errors and proof.get('evidence_kind') == 'visual' and not fallback)
            sentences_report.append(record)
            issues.extend(dict(code=code, scene_id=sid, sentence=index + 1) for code in errors)
    if total != int(target):
        issues.append(dict(code='EXACT_SENTENCE_TARGET_MISMATCH', expected=int(target), actual=total))
    if allow_visual_fallback:
        fallback_ids = {s.get('scene_id') or s.get('event_id') for s in scenes if s.get('visual_fallback')}
        recoverable = {'UNVERIFIED_VISUAL', 'CONTENT_AUDIT_NOT_PASSED',
                       'SOURCE_SIGNATURE_INVALID', 'SENTENCE_VISUAL_UNRELATED'}
        continuing_ids = {s.get('scene_id') or s.get('event_id') for s in scenes
                          if s.get('continue_on_content_error') and s.get('visual_fallback')}
        quality_codes = {'DUPLICATE_NARRATION', 'NARRATION_FLOW_CONFLICT'}
        quality_warnings = [r for r in issues if r.get('scene_id') in continuing_ids
                            and r['code'] in quality_codes]
        issues = [r for r in issues if r not in quality_warnings]
        warnings = [r for r in issues if r.get('scene_id') in fallback_ids and r['code'] in recoverable]
        issues = [r for r in issues if r not in warnings]
        warnings.extend(quality_warnings)
    direct = sum(row['direct'] for row in sentences_report)
    direct_ratio = direct / total if total else 0.0
    if minimum_direct_ratio is not None and direct_ratio < minimum_direct_ratio:
        issues.append(dict(code='DIRECT_VISUAL_COVERAGE_SHORTAGE', direct=direct,
                           actual=total, minimum_ratio=minimum_direct_ratio))
    return dict(passed=not issues, target=int(target), actual=total,
                linked_sentence_count=sum(r['passed'] for r in sentences_report),
                direct_visual_count=direct, direct_visual_ratio=direct_ratio,
                sentences=sentences_report, issues=issues, warnings=warnings)


def enforce_sentence_visual_contract(payload, target, duration=None, **options):
    report = inspect_sentence_visual_contract(payload, target, duration, **options)
    if not report['passed']:
        first = report['issues'][0]
        raise ValueError('SENTENCE_VISUAL_EXPORT_BLOCKED:' + str(first)
                         + f'; target={report["target"]}; actual={report["actual"]}')
    return report


def validate_render_source_binding(submitted, approved_timeline):
    """Keep edited narration or time ranges from bypassing the source proof."""
    from tts_engine import parse_sentences_and_visual_beats

    texts, starts, ends, groups = parse_sentences_and_visual_beats(
        approved_timeline.splitlines(), strict_source_ranges=True)
    expected = []
    for text, start, end, group in zip(texts, starts, ends, groups):
        if text.startswith(('<VOICE=', '<SFX=')):
            continue
        expected.extend((beat['text'], beat.get('start'), beat.get('end')) for beat in (
            group or [{'text': text, 'start': start, 'end': end}]))
    actual = [(text, start, end) for _, text, start, end in submitted]
    normalize = lambda rows: [(' '.join(text.split()), start, end) for text, start, end in rows]
    if normalize(actual) != normalize(expected):
        raise ValueError('RENDER_SOURCE_BINDING_CHANGED: loi ke hoac timestamp da thay doi sau khi khoa hinh.')


def _preflight_source_window(source):
    start, end = source.get('start_seconds'), source.get('end_seconds')
    return (float(start) if start is not None else seconds(source.get('start')),
            float(end) if end is not None else seconds(source.get('end')))


def preflight_visual_plan(plan, duration, *, check_estimated_coverage=False):
    """Check the source inventory before asking the model to write any prose."""
    count = 0
    for group in plan.get('events_by_part') or []:
        for event in group:
            quota = int(event.get('sentence_quota') or 0)
            count += quota
            sources = event.get('visual_sources') or []
            if quota < 1 or not sources or not event.get('observed_facts'):
                raise ValueError('VISUAL_PLAN_NOT_READY:' + event['event_id'])
            if event.get('narration_unit_version'):
                from narration_units import validate_narration_unit_order
                slots = event.get('sentence_slots') or []
                if len(slots) != quota or len({u.get('unit_id') for u in slots}) != quota:
                    raise ValueError('NARRATION_UNIT_PLAN_COUNT_INVALID:' + event['event_id'])
                validate_narration_unit_order(event)
                facts = {f['fact_id'] for f in event['observed_facts']}
                for slot in slots:
                    if not slot.get('shot_ids') or not slot.get('visual_ids') or not slot.get('fact_ids') or not set(slot['fact_ids']) <= facts:
                        raise ValueError('NARRATION_UNIT_PLAN_SOURCE_MISSING:' + slot['unit_id'])
            shots = set()
            for source in sources:
                try:
                    start, end = _preflight_source_window(source)
                except (ValueError, TypeError, OverflowError) as exc:
                    raise ValueError('VISUAL_PLAN_SOURCE_TIME_INVALID:' + event['event_id']) from exc
                if not math.isfinite(start + end) or not 0 <= start < end <= duration + .05:
                    raise ValueError('VISUAL_PLAN_SOURCE_OUTSIDE_VIDEO:' + event['event_id'])
                shots.update(source.get('shot_ids') or [source.get('shot_id')])
            for fact in event['observed_facts']:
                if not set(fact.get('shot_ids') or []) & shots:
                    raise ValueError('VISUAL_PLAN_FACT_WITHOUT_SOURCE:' + fact['fact_id'])
    target = int(plan['sentence_contract']['target_count'])
    if count != target:
        raise ValueError(f'VISUAL_PLAN_SENTENCE_TARGET_MISMATCH:{count}/{target}')
    if check_estimated_coverage:
        _check_estimated_footage(plan, duration)
    return dict(passed=True, target=target, planned=count, **(plan.get('footage_budget') or {}))


def _check_estimated_footage(plan, duration):
    from video_renderer import build_visual_edit_plan, require_visual_coverage

    clips = (plan.get('visual_draft') or {}).get('clips')
    if not clips:
        events = [event for group in plan['events_by_part'] for event in group]
        target_words = sum(event['tts_target_words'] for event in events)
        for event in events:
            windows = sorted(_preflight_source_window(s) for s in event['visual_sources'])
            end, available = 0.0, 0.0
            for start, stop in windows:
                available += max(0.0, stop - max(end, start))
                end = max(end, stop)
            estimated = plan['draft_target_seconds'] * event['tts_target_words'] / target_words
            if available + 1 / 30 < estimated:
                raise ValueError(f'VISUAL_FOOTAGE_SHORTAGE: {event["event_id"]}; '
                                 f'{available:.2f}s hinh / {estimated:.2f}s loi doc du kien.')
        return
    if plan.get('event_step_edit'):
        from video_renderer import verified_recap_edits
        durations = [clip['timeline_end'] - clip['timeline_start'] for clip in clips]
        edits = verified_recap_edits(durations, clips, source_end=duration,
                                    excluded_shots=plan.get('confirmed_non_story_shots') or ())
        require_visual_coverage(edits, allow_end_hold=True)
        return
    shots = [dict(shot, prefer_continuity=True) for clip in clips for shot in clip['shots']]
    edits = build_visual_edit_plan(
        [clip['timeline_end'] - clip['timeline_start'] for clip in clips],
        [clip['source_start'] for clip in clips], [clip['source_end'] for clip in clips],
        duration, strict_visual_lock=True, extend_to_next_shot=False,
        visual_draft_shots=shots,
        excluded_source_shots=plan.get('confirmed_non_story_shots') or (),
    )
    if not plan.get('footage_budget'):
        require_visual_coverage(edits, [clip['unit_id'] for clip in clips])
        return
    from video_renderer import recap_cut_spans, verified_recap_edits

    cursor = 0.0
    for index, clip in enumerate(clips):
        windows = []
        for a, b in sorted(clip['verified_windows']):
            if windows and a <= windows[-1][1] + 1e-6:
                windows[-1][1] = max(windows[-1][1], b)
            else:
                windows.append([a, b])
        used = []
        remaining = clip['timeline_end'] - clip['timeline_start']
        following = clips[index + 1] if index + 1 < len(clips) else None
        independent = not following or following['source_start'] >= windows[-1][1] - 1e-6
        anchors = sorted({point for shot in clip['shots'] for point in shot['anchors']})
        for window_index, (left, right) in enumerate(windows):
            a = max(left, cursor)
            end = right
            if independent and window_index + 1 < len(windows):
                later = windows[window_index + 1:]
                end = min(right, a + max(remaining / (len(later) + 1),
                                         remaining - sum(b - a for a, b in later)))
            length = min(max(0, end - a), remaining)
            if length > 1e-6:
                local_anchors = [point for point in anchors if a <= point < right]
                if independent and local_anchors and local_anchors[-1] >= a + length:
                    a = min(right - length, max(a, local_anchors[-1] + .001 - length))
                used.extend(recap_cut_spans(a, length))
                cursor = a + length
                remaining -= length
        clip['planned_cuts'] = used
        clip['reserved_end'] = next((b for a, b in windows if a < cursor <= b), cursor)
        clip['reserve_windows'] = [[max(a, cursor), b] for a, b in windows if b > cursor]
    for clip, following in zip(clips, clips[1:]):
        if following['planned_cuts']:
            boundary = following['planned_cuts'][0][0]
            clip['reserved_end'] = min(clip['reserved_end'], boundary)
            clip['reserve_windows'] = [[a, min(b, boundary)] for a, b in clip['reserve_windows']
                                       if a < boundary]
    durations = [clip['timeline_end'] - clip['timeline_start'] for clip in clips]
    checked = verified_recap_edits(durations, clips)
    require_visual_coverage(checked)
    plan['footage_budget']['planned_cut_count'] = sum(len(clip['planned_cuts']) for clip in clips)
    plan['footage_budget']['planned_seconds'] = round(sum(edit['source_duration'] for edit in checked), 3)
