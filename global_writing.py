"""One source timeline, written as consecutive small batches."""
import copy


def global_writing_plan(plan):
    result = copy.deepcopy(plan)
    events = [e for group in result.get('events_by_part') or [] for e in group]
    if not events:
        raise ValueError('GLOBAL_WRITING_PLAN_EMPTY')
    duration = float(result['boundaries'][-1])
    summaries = list(dict.fromkeys(str(s).strip() for s in result.get('summaries') or [] if str(s).strip()))
    beats = [b for group in result.get('story_beats_by_part') or [] for b in group]
    result.update(events_by_part=[events], boundaries=[0.0, duration],
        summaries=summaries or [''], story_beats_by_part=[beats],
        writing_layout='global_batches_v1')
    contract = result.setdefault('scene_contract', {})
    contract['part_scene_counts'] = [len(events)]
    contract['part_word_targets'] = [int(contract.get('target_words') or 0)]
    return result


def limit_terminal_ending(plan):
    """Keep up to three verified aftermath situations at the tail of the story."""
    events = plan['events_by_part'][0]
    boundary = len(events)
    while (boundary and events[boundary - 1].get('story_role') == 'ending'
           and not events[boundary - 1].get('contains_action')):
        boundary -= 1
    if boundary == len(events):
        return plan
    result = copy.deepcopy(plan)
    events = result['events_by_part'][0]
    ending = events[max(boundary, len(events) - 3):]
    for event in ending:
        event['brief_ending'] = True
    result['events_by_part'][0] = events[:boundary] + ending
    count = boundary + len(ending)
    result['scene_contract'].update(scene_count=count, part_scene_counts=[count])
    return result


def limit_timeline_events(plan, target_count):
    """Share narration slots between adjacent events without dropping events."""
    from evidence_writer import supported_facts

    events = plan['events_by_part'][0]
    if len(events) <= target_count:
        return plan
    result = copy.deepcopy(plan)
    ending = [row for row in result['events_by_part'][0] if row.get('brief_ending')]
    rows = [row for row in result['events_by_part'][0] if not row.get('brief_ending')]
    main_count = target_count - len(ending)
    if main_count < 1:
        raise ValueError('SENTENCE_BUDGET_TOO_SMALL: can cho cho dien bien chinh va hau ket.')
    batches = []
    for index in range(main_count):
        members = rows[len(rows) * index // main_count:len(rows) * (index + 1) // main_count]
        first, last = members[0], members[-1]
        if len(members) > 1:
            first['contains_action'] = any(event.get('contains_action') for event in members)
            groups = [[fact['fact_id'] for fact in supported_facts(event)] for event in members]
            for key in ('observed_facts', 'grounded_facts', 'visual_sources'):
                first[key] = [item for event in members for item in event.get(key, [])]
            first['planned_fact_ids'] = [fact['fact_id'] for fact in first['observed_facts']]
            first['characters'] = list(dict.fromkeys(
                actor for event in members for actor in event.get('characters', [])))
            first['end_seconds'] = max(event['end_seconds'] for event in members)
            first['event'] = ' '.join(event.get('event', '') for event in members)
            first['narration_focus'] = first['event']
            first['combined_event_ids'] = [event['event_id'] for event in members]
            first['combined_fact_groups'] = groups
            for field in ('state_after', 'result', 'consequence', 'outcome'):
                first[field] = last.get(field, '')
        batches.append(first)
    result['events_by_part'][0] = batches + ending
    result['scene_contract'].update(scene_count=target_count, part_scene_counts=[target_count])
    return result
