"""Situation-sized narration and a film-wide, append-only identity registry."""
import copy
import math
import re


def normalize_non_story_ranges(rows, duration):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        try:
            start, end = float(row['start_seconds']), float(row['end_seconds'])
            confidence = float(row.get('confidence', 0))
        except (KeyError, TypeError, ValueError):
            continue
        if (all(math.isfinite(v) for v in (start, end, confidence))
                and 0 <= start < end <= duration and confidence >= .9
                and row.get('kind') in {'logo', 'opening', 'credits', 'outro', 'ending_montage',
                                        'advertisement', 'trailer', 'promo'}):
            result.append(dict(row, start_seconds=start, end_seconds=end))
    return sorted(result, key=lambda r: r['start_seconds'])


def character_registry(outline, chunks=(), transcript_segments=None):
    from character_identity import profile, merge_profile, canonical_id, fold
    strict = transcript_segments is not None
    shots = {sid for chunk in chunks for event in chunk.get('events') or []
             for fact in event.get('grounded_facts') or [] for sid in fact.get('shot_ids') or []}
    rows = {}
    for character in (outline or {}).get('characters') or []:
        if not isinstance(character, dict):
            continue
        cid = canonical_id(character.get('id'), rows)
        if cid:
            row = profile(dict(character, id=cid), transcript_segments, None, strict)
            if cid in rows:
                if (rows[cid].get('proposed_name') and row.get('proposed_name')
                        and fold(rows[cid]['proposed_name']) != fold(row['proposed_name'])):
                    rows[cid]['identity_conflict'] = 'duplicate_global_id'
                    row['name_status'] = 'candidate'
                rows[cid] = merge_profile(rows[cid], row)
            else:
                rows[cid] = row
    for chunk in chunks:
        for character in chunk.get('characters') or []:
            cid = canonical_id(character.get('canonical_id'), rows)
            if not cid:
                continue
            row = profile(dict(character, id=cid, canonical_id=cid), transcript_segments, shots, strict)
            if cid in rows:
                rows[cid] = merge_profile(rows[cid], row)
            else:
                rows[cid] = row
    used = {}
    for cid, row in rows.items():
        key = fold(row['neutral_alias'])
        if key in used and used[key] != cid:
            row['neutral_alias'] += f' thứ {int(cid[1:])}'
        used[fold(row['neutral_alias'])] = cid
        row['display_name'] = row.get('name') or row['neutral_alias']
    return list(rows.values())


def _label(value):
    return ' '.join(re.findall(r"[^\W_]+", str(value).casefold()))


def _feature_matches(feature, reference):
    left, right = _label(feature), _label(reference)
    return bool(left and right and (left == right or (' ' + left + ' ') in (' ' + right + ' ')))


def bind_character_registry(payload, registry, identity_shot_ids=None, transcript_segments=None,
                            *, trust_visual_names=False):
    """Resolve people by stable IDs; render only explicit tokens/name spans."""
    from character_identity import (ACTOR_TOKEN, VERSION, canonical_id, confidence, clean_list,
        profile, merge_profile, verify_name_evidence, render_ids, safe_name_mentions)
    result = copy.deepcopy(payload)
    strict = transcript_segments is not None
    known = {c['id']: c for c in character_registry({'characters': registry},
        transcript_segments=transcript_segments)}
    valid_shots = (set(identity_shot_ids) if identity_shot_ids is not None else
        {sid for e in result.get('events') or [] for f in e.get('grounded_facts') or []
         for sid in f.get('shot_ids') or []})
    next_id = max([int(k[1:]) for k in known] or [0]) + 1
    local_labels = {cid: c.get('display_name') or c.get('name') or c.get('neutral_alias')
                    for cid, c in known.items()}
    local_canonical, legacy_names = {}, {}
    def name_key(value):
        return tuple(sorted(_label(value).split()))
    def feature_score(character, features):
        stable = clean_list(character.get('stable_features'))
        references = stable + clean_list(character.get('face_features')) + clean_list(character.get('body_features'))
        references += clean_list(character.get('distinctive_features'))
        references += clean_list(character.get('appearance_variants'))
        matched_refs = set()
        for feature in features:
            owners = [r for r in references if _feature_matches(feature, r)]
            if owners:
                matched_refs.add(_label(owners[0]))
            elif _feature_matches(feature, character.get('visual_signature', '')):
                matched_refs.add('signature:' + _label(feature))
        stable_hit = any(_label(r) in matched_refs for r in stable)
        return len(matched_refs) if len(matched_refs) >= 2 and (stable_hit or not stable) else 0
    for c in result.get('characters') or []:
        local_id = str(c.get('id') or '').upper()
        proposed = str(c.get('name') or '').strip()
        evidence = c.get('identity_evidence') or {}
        evidence = evidence if isinstance(evidence, dict) else {}
        features = clean_list(evidence.get('matched_features'))
        features = [f for i, f in enumerate(features)
                    if not any(_feature_matches(f, earlier) for earlier in features[:i])]
        shot_ids = [sid for sid in clean_list(evidence.get('shot_ids')) if sid in valid_shots]
        observed = bool(shot_ids)
        score = confidence(c.get('match_confidence'))
        name_proved = verify_name_evidence(proposed, c.get('name_evidence'), transcript_segments, valid_shots)
        if not strict:
            name_proved = name_proved or bool(proposed and isinstance(c.get('name_evidence'), str) and c['name_evidence'].strip())
        requested = canonical_id(c.get('canonical_id') or (
            '' if trust_visual_names else c.get('id')), known)
        cid = requested if requested in known else ''
        named = [key for key, r in known.items() if proposed and name_key(proposed) in
            {name_key(n) for n in [r.get('name', ''), r.get('proposed_name', '')]
                + list(r.get('aliases') or []) + list(r.get('name_alias_candidates') or []) if n}]
        if len(named) == 1 and known[named[0]].get('name_source') == 'gemini':
            c['name_source'] = 'gemini'
        # Clip-local P IDs can collide with IDs allocated in earlier clips.
        if len(named) == 1:
            cid = named[0]
        visual_candidates = [key for key, r in known.items() if feature_score(r, features)]
        if not cid and len(visual_candidates) == 1:
            cid = visual_candidates[0]
        if trust_visual_names and proposed and observed and score >= .9 and len(features) >= 2:
            c['name_source'] = 'gemini'
        target = known.get(cid)
        conflict, ambiguous = False, False
        if target:
            names = {name_key(n) for n in [target.get('name', ''), target.get('proposed_name', '')]
                     + list(target.get('aliases') or []) if n}
            conflict = bool(proposed and names and name_key(proposed) not in names)
            target_score = feature_score(target, features)
            ambiguous = bool(target_score and any(feature_score(r, features) >= target_score
                for key, r in known.items() if key != cid) and not name_proved)
            gemini_named = (c.get('name_source') == 'gemini' and len(named) == 1 and named[0] == cid
                            and (not visual_candidates or cid in visual_candidates))
            accepted = observed and score >= .9 and bool(target_score or gemini_named) and not conflict and not ambiguous
            if conflict:
                # Never render a different person using the colliding ID's name.
                cid = ''
                target = profile(dict(c, id='P00', canonical_id='P00', confidence=score,
                    neutral_alias=c.get('alias') or 'người chưa xác định'),
                    transcript_segments, valid_shots, strict)
        else:
            accepted = observed and score >= .9 and len(features) >= 2
            if accepted:
                cid = f'P{next_id:02d}'
                next_id += 1
                target = profile(dict(c, id=cid, canonical_id=cid, confidence=score,
                    stable_features=features), transcript_segments, valid_shots, strict)
                if any(_label(target['neutral_alias']) == _label(r.get('neutral_alias', '')) for r in known.values()):
                    target['neutral_alias'] += f' thứ {int(cid[1:])}'
                    target['display_name'] = target.get('name') or target['neutral_alias']
            else:
                cid = ''
                target = profile(dict(c, id='P00', canonical_id='P00', name='', proposed_name=proposed,
                    neutral_alias=c.get('alias') or 'người chưa xác định'), transcript_segments, valid_shots, strict)
        c.update(canonical_id=cid, proposed_name=proposed,
                 identity_match_status='matched' if accepted else 'pending',
                 current_view_status='matched' if accepted else 'pending',
                 identity_status='confirmed' if accepted else 'unknown',
                 identity_confidence=score if accepted else 0.0,
                 character_registry_version=VERSION)
        c['name_candidates'] = [{'name': proposed, 'evidence': copy.deepcopy(c.get('name_evidence')),
            'status': 'confirmed' if name_proved else 'candidate'}] if proposed else []
        if conflict:
            c['identity_conflict'] = 'conflicting_name'
        gemini_name = c.get('name_source') == 'gemini' and bool(proposed) and score >= .9
        name_proved = name_proved or gemini_name
        if accepted and not target.get('name') and name_proved:
            target.update(name=proposed, name_status='confirmed', name_verified=not gemini_name and strict,
                          name_source=c.get('name_source', target.get('name_source', '')),
                          name_evidence=copy.deepcopy(c.get('name_evidence')), display_name=proposed)
        if accepted:
            observed_profile = dict(c, reference_shot_ids=shot_ids)
            observed_profile['appearance_variants'] = clean_list(c.get('appearance_variants'))
            if c.get('visual_signature') and c['visual_signature'] != target.get('visual_signature'):
                observed_profile['appearance_variants'].append(c['visual_signature'])
            target = merge_profile(target, observed_profile)
        else:
            target = merge_profile(target, c)
        c['name'] = (target.get('name') or '') if not conflict else ''
        c['name_status'] = target.get('name_status', 'generated')
        c['name_verified'] = target.get('name_verified', False)
        c['neutral_alias'] = target['neutral_alias']
        c['alias'] = target['neutral_alias']
        c['display_name'] = (c['name'] if accepted else '') or c['neutral_alias']
        c['name_evidence'] = copy.deepcopy(target.get('name_evidence') or c.get('name_evidence'))
        for field in ('identity_group', 'entity_kind', 'naming_basis', 'relationship_evidence'):
            if field in target:
                c[field] = copy.deepcopy(target[field])
        for field in ('stable_features', 'face_features', 'body_features', 'distinctive_features',
                      'appearance_variants', 'reference_shot_ids', 'appearances',
                      'verified_reference_seconds', 'reference_frames', 'name_candidates'):
            c[field] = copy.deepcopy(target.get(field) or [])
        if not accepted:
            c['identity_conflict'] = ('conflicting_name' if conflict else
                'ambiguous_visual_match' if ambiguous else 'insufficient_current_view')
        else:
            c.pop('identity_conflict', None)
        if cid:
            known[cid] = dict(copy.deepcopy(target), id=cid)
        local_labels[local_id] = c['display_name']
        local_canonical[local_id] = cid if accepted else ''
        if proposed:
            legacy_names[local_id] = (proposed, c['display_name'])
    for event in result.get('events') or []:
        actors = [str(i).upper() for i in event.get('characters') or []]
        replacements = dict(legacy_names[i] for i in actors if i in legacy_names)
        event.setdefault('raw_event', event.get('event', ''))
        modern = any('actor_ids' in f for f in event.get('grounded_facts') or [])
        event['identity_tokens_rendered'] = modern
        event['event'] = render_ids(event['raw_event'] if modern else
            safe_name_mentions(event['raw_event'], replacements), local_labels, allow_bare=not modern)
        event['character_refs'] = [dict(local_id=i, character_id=local_canonical.get(i) or None,
            display_name=local_labels.get(i, 'người chưa xác định')) for i in actors]
        for fact in event.get('grounded_facts') or []:
            fact.setdefault('raw_text', fact.get('text', ''))
            modern_fact = 'actor_ids' in fact
            fact['identity_tokens_rendered'] = modern_fact
            fact['text'] = render_ids(fact['raw_text'] if modern_fact else
                safe_name_mentions(fact['raw_text'], replacements), local_labels, allow_bare=not modern_fact)
            fact_actors = list(dict.fromkeys(
                [str(i).upper() for i in fact.get('actor_ids') or []]
                + [(match[1] or match[2]).upper() for match in ACTOR_TOKEN.finditer(fact['raw_text'])]))
            fact['actor_ids'] = fact_actors
            fact['canonical_actor_ids'] = [local_canonical[i] for i in fact_actors if local_canonical.get(i)]
            subject = ACTOR_TOKEN.match(fact['raw_text'].lstrip())
            if subject:
                fact['canonical_subject_id'] = local_canonical.get((subject[1] or subject[2]).upper()) or ''
    result['character_registry_version'] = VERSION
    return result


def registry_audit_payload(registry, chunks):
    canonical = [dict(copy.deepcopy(c), id=c['id']) for c in registry]
    links = []
    for chunk in chunks:
        for c in chunk.get('characters') or []:
            cid = c.get('canonical_id')
            if (cid in {r['id'] for r in canonical}
                    and c.get('identity_match_status') == 'matched'):
                links.append({'local_id': c['id'], 'canonical_id': cid,
                              'confidence': 1.0, 'basis': 'direct_transition',
                              'reason': 'Persistent visual identity registry; name remains registry-owned.'})
    return {'canonical_characters': canonical, 'identity_links': links}


def merge_supplemental_events(chunk, events):
    """Reconcile a second viewing without mutating established observations."""
    established = list(chunk['events'])
    known = {(_label(fact['text']), tuple(sorted(fact['shot_ids'])))
             for event in chunk['events'] for fact in event.get('grounded_facts') or []}
    decisions = {}
    for incoming in events:
        event = copy.deepcopy(incoming)
        shots = {sid for fact in event['grounded_facts'] for sid in fact['shot_ids']}
        context = event.get('scene_context') or {}
        owners = [row for row in established if any(source['shot_id'] in shots
                  for source in row.get('visual_sources') or [])]
        matches = []
        for row in owners:
            old = row.get('scene_context') or {}
            comparable = [(_label(old[k]), _label(context[k])) for k in ('location', 'time_context', 'goal')
                          if old.get(k) and context.get(k)]
            actors = set(row.get('characters') or []) & set(event.get('characters') or [])
            if all(left == right for left, right in comparable) and (actors or len(comparable) >= 2):
                matches.append(row)
        owner = matches[0] if len(matches) == 1 else None
        new_facts = []
        for fact in event['grounded_facts']:
            key = (_label(fact['text']), tuple(sorted(fact['shot_ids'])))
            overlapping_duplicate = any(
                _label(old['text']) == _label(fact['text'])
                and set(old['shot_ids']) & set(fact['shot_ids'])
                for row in chunk['events'] for old in row.get('grounded_facts') or [])
            # A review window can straddle two situations.  Only reject a fact
            # when *that fact's* shots collide with an incompatible established
            # situation; unrelated later shots in the same incoming event remain
            # usable.  This also prevents two supplemental passes from making an
            # earlier accepted fact ambiguous in build_situation_plan.
            fact_owners = [row for row in owners if any(
                source.get('shot_id') in set(fact.get('shot_ids') or [])
                for source in row.get('visual_sources') or [])]
            incompatible_owner = bool(fact_owners and (
                owner is None or owner not in fact_owners
                or any(row is not owner for row in fact_owners)))
            reason = ('duplicate' if key in known or overlapping_duplicate else 'conflicting_primary_situation'
                      if incompatible_owner else 'merged' if owner else 'new')
            decisions[fact['fact_id']] = reason
            if reason in ('merged', 'new'):
                new_facts.append(fact)
                known.add(key)
        if not new_facts:
            continue
        event['grounded_facts'] = new_facts
        if owner:
            event['situation_id'] = owner.get('situation_id') or owner['evidence_id']
            event['scene_context'] = copy.deepcopy(owner.get('scene_context') or {})
            event['story_role'] = owner.get('story_role') or event.get('story_role')
            owner['grounded_facts'].extend(copy.deepcopy(new_facts))
            sources = {source['shot_id']: source for source in owner.get('visual_sources') or []}
            for source in event.get('visual_sources') or []:
                sid = source.get('shot_id')
                if sid not in {sid for fact in new_facts for sid in fact['shot_ids']}:
                    continue
                if sid in sources:
                    sources[sid]['start_seconds'] = min(sources[sid]['start_seconds'], source['start_seconds'])
                    sources[sid]['end_seconds'] = max(sources[sid]['end_seconds'], source['end_seconds'])
                    sources[sid]['fact_ids'] = list(dict.fromkeys(
                        list(sources[sid].get('fact_ids') or []) + list(source.get('fact_ids') or [])))
                else:
                    sources[sid] = copy.deepcopy(source)
            owner['visual_sources'] = sorted(sources.values(), key=lambda source: source['start_seconds'])
            owner['characters'] = list(dict.fromkeys(
                list(owner.get('characters') or []) + list(event.get('characters') or [])))
            owner['contains_action'] = bool(owner.get('contains_action') or event.get('contains_action'))
            owner['start_seconds'] = min(owner['start_seconds'], event['start_seconds'])
            owner['end_seconds'] = max(owner['end_seconds'], event['end_seconds'])
            continue
        else:
            event['supplemental_observation'] = True
        chunk['events'].append(event)
        established.append(event)
    chunk['events'].sort(key=lambda event: event['start_seconds'])
    return decisions


def merge_supplement_without_losing_proof(chunks, index, events, build_plan):
    """Commit supplemental observations only if the existing proofs survive."""
    def proof_ids(plan):
        return {fid for group in (plan or {}).get('events_by_part', []) for event in group
                for fid in event.get('planned_fact_ids', [])}

    accepted = chunks
    protected = proof_ids(build_plan(accepted))
    decisions, rejected = {}, {}

    def try_merge(incoming):
        nonlocal accepted, protected
        if not incoming:
            return
        trial = list(accepted)
        trial[index] = copy.deepcopy(accepted[index])
        result = merge_supplemental_events(trial[index], incoming)
        if not any(reason in ('new', 'merged') for reason in result.values()):
            decisions.update(result)
            return
        candidate = proof_ids(build_plan(trial))
        lost = protected - candidate
        if not lost:
            accepted, protected = trial, candidate
            decisions.update(result)
        elif len(incoming) > 1:
            middle = len(incoming) // 2
            try_merge(incoming[:middle])
            try_merge(incoming[middle:])
        else:
            event = incoming[0]
            facts = event['grounded_facts']
            if len(facts) <= 1:
                for fact in facts:
                    fid = fact['fact_id']
                    decisions[fid] = 'would_remove_existing_proof'
                    rejected[fid] = sorted(lost)
                return
            middle = len(facts) // 2
            for subset in (facts[:middle], facts[middle:]):
                shots = {sid for fact in subset for sid in fact['shot_ids']}
                visuals = [source for source in event.get('visual_sources', [])
                           if source['shot_id'] in shots]
                scoped = dict(event, grounded_facts=subset, visual_sources=visuals)
                if visuals:
                    scoped.update(start_seconds=min(source['start_seconds'] for source in visuals),
                                  end_seconds=max(source['end_seconds'] for source in visuals))
                try_merge([scoped])

    try_merge(events)
    return accepted, decisions, rejected


def short_footage_review_ranges(plan, evidence_windows, duration):
    """Review short proof and action sequences with unresolved source intervals."""
    if not plan:
        return set()
    ranges = set()
    for group in plan['events_by_part']:
        for event in group:
            start, end = event['start_seconds'], event['end_seconds']
            action_text = ' '.join(str(event.get(key) or '') for key in ('event', 'narration_focus'))
            action_text += ' ' + ' '.join(str(f.get('text') or '') for f in event.get('observed_facts') or [])
            detailed_action = event.get('contains_action') and (
                event.get('story_role') == 'climax' or re.search(
                    r'\b(?:fight\w*|attack\w*|chas\w*|pursu\w*|battle|combat|rescu\w*|dodg\w*|escap\w*|'
                    r'đánh|tấn công|truy đuổi|rượt|né|giao chiến|giải cứu|chiến đấu)\b',
                    action_text, re.I))
            if detailed_action:
                facts = event.get('observed_facts') or []
                windows = sorted((float(s['start_seconds']), float(s['end_seconds']))
                                 for s in event.get('visual_sources') or [])
                cursor = start
                gaps = []
                for left, right in windows:
                    if left - cursor >= 6:
                        gaps.append((cursor, left))
                    cursor = max(cursor, right)
                if end - cursor >= 6:
                    gaps.append((cursor, end))
                if end - start >= 24 and len(facts) < math.ceil((end - start) / 12):
                    gaps.append((start, end))
                for left, right in gaps:
                    for i, (a, b) in enumerate(evidence_windows):
                        low, high = max(0.0, a, left - 6), min(duration, b, right + 6)
                        if high > low:
                            ranges.add((i, low, high))
            if end - start >= (3 if event.get('contains_action') else 2):
                continue
            center = (start + end) / 2
            match = next(((i, a, b) for i, (a, b) in enumerate(evidence_windows)
                          if a <= center < b), None)
            if match:
                i, a, b = match
                left = max(0.0, a, 6 * math.floor(start / 6) - 6)
                right = min(duration, b, 6 * math.ceil(end / 6) + 6)
                if right - left > end - start + .05:
                    ranges.add((i, left, right))
    return ranges


def build_situation_plan(chunks, outline, duration, target_words, *, single_timeline=False):
    """One real situation owns many facts/shots; duration never creates sentence slots."""
    events = []
    used_facts = set()
    beats = (outline or {}).get('story_beats') or []
    # Resolve evidence in source order FIRST. A character's scene can return
    # after another storyline; never keep both appearances in one crossing range.
    atomic = []
    candidate_sources = {}
    # The overview can be wrong by minutes. Exclusion requires shot IDs read
    # during the existing detailed pass; explicit story evidence wins conflicts.
    blocked = [s for c in chunks for s in c.get('confirmed_non_story_shots') or []]
    blocked_ids = {shot['shot_id'] for shot in blocked if shot.get('shot_id')}
    # Lookahead belongs to the next clip's core interval. Pick one observer
    # before grouping; clip-local situation IDs cannot identify cross-clip
    # duplicates, and both views must never reserve the same source frames.
    claims = {}
    anchored_claims = set()
    primary_claims = set()
    for ci, chunk in enumerate(chunks):
        for source in chunk.get('events') or []:
            sources = source.get('visual_sources') or []
            confirmed = [fact for fact in source.get('grounded_facts') or []
                         if fact.get('status', 'confirmed') == 'confirmed']
            if not confirmed and source.get('grounded_facts'):
                continue
            eligible_shots = {sid for fact in confirmed for sid in fact.get('shot_ids') or []}
            for shot in sources:
                if shot.get('shot_id') and (not confirmed or shot['shot_id'] in eligible_shots):
                    claims.setdefault(shot['shot_id'], []).append((ci, shot))
                    if not source.get('supplemental_observation'):
                        primary_claims.add((ci, shot['shot_id']))
            for fact in confirmed:
                for shot in sources:
                    sid = shot.get('shot_id')
                    if sid in (fact.get('shot_ids') or []) and any(
                        float(shot['start_seconds']) <= point < float(shot['end_seconds'])
                        for point in fact.get('visual_anchor_seconds', [])
                    ):
                        anchored_claims.add((ci, sid))
    shot_owner = {}
    for sid, views in claims.items():
        center = (min(float(s['start_seconds']) for _, s in views)
                  + max(float(s['end_seconds']) for _, s in views)) / 2
        def ownership_rank(ci):
            chunk = chunks[ci]
            start = float(chunk.get('start_seconds', 0))
            end = float(chunk.get('primary_end_seconds', chunk.get('end_seconds', duration)))
            return ((ci, sid) not in primary_claims, (ci, sid) not in anchored_claims, not start <= center < end,
                    max(start - center, center - end, 0), ci)
        shot_owner[sid] = min({ci for ci, _ in views}, key=ownership_rank)
    # A source window cannot prove two incompatible situations. Keep these
    # claims for diagnosis instead of joining their prose or guessing an owner.
    ambiguous = set()
    rejected_facts = {}
    shot_situations = {}
    for ci, chunk in enumerate(chunks):
        owners = {}
        for source in chunk.get('events') or []:
            context = source.get('scene_context') or {}
            owner = (str(source.get('situation_id') or source.get('evidence_id') or id(source)),
                     tuple(_label(context.get(k, '')) for k in ('location', 'time_context', 'goal')))
            for fact in source.get('grounded_facts') or []:
                if fact.get('status', 'confirmed') != 'confirmed':
                    continue
                for sid in fact.get('shot_ids') or []:
                    if source.get('supplemental_observation') and (ci, sid) in primary_claims:
                        continue
                    if sid in owners and owners[sid] != owner:
                        ambiguous.add((ci, sid))
                    owners[sid] = owner
                    shot_situations[ci, sid] = source
    for chunk_index, chunk in enumerate(chunks):
        for source in chunk.get('events') or []:
            if source.get('content_kind', 'story') != 'story':
                continue
            sources = {s['shot_id']: s for s in source.get('visual_sources') or [] if s.get('shot_id')}
            for fact in source.get('grounded_facts') or []:
                if fact.get('fact_id') in used_facts or fact.get('status', 'confirmed') != 'confirmed':
                    continue
                from evidence_writer import unsupported_dialogue_fact
                if unsupported_dialogue_fact(fact):
                    rejected_facts[fact['fact_id']] = 'unsupported_dialogue'
                    continue
                candidates = [sources[sid] for sid in fact.get('shot_ids') or []
                              if sid in sources and sid not in blocked_ids and shot_owner.get(sid) == chunk_index
                              and (chunk_index, sid) not in ambiguous
                              and (not source.get('supplemental_observation') or (chunk_index, sid) not in primary_claims)]
                destination, destination_index = source, chunk_index
                if single_timeline and not candidates:
                    context = source.get('scene_context') or {}
                    for sid in fact.get('shot_ids') or []:
                        owner_index = shot_owner.get(sid)
                        owner = shot_situations.get((owner_index, sid))
                        if (owner_index is None or abs(owner_index - chunk_index) != 1
                                or not owner or sid not in sources or sid in blocked_ids
                                or (owner_index, sid) in ambiguous or (chunk_index, sid) in ambiguous
                                or owner.get('content_kind', 'story') != 'story'
                                or (owner.get('story_role') == 'ending') != (source.get('story_role') == 'ending')):
                            continue
                        owner_context = owner.get('scene_context') or {}
                        comparable = [(context[k], owner_context[k]) for k in ('location', 'time_context', 'goal')
                                      if context.get(k) and owner_context.get(k)]
                        shared_actors = set(source.get('characters') or []) & set(owner.get('characters') or [])
                        if (not comparable or any(_label(a) != _label(b) for a, b in comparable)
                                or (not shared_actors and len(comparable) < 2)):
                            continue
                        if any(_label(row['text']) == _label(fact['text']) and sid in row.get('shot_ids', [])
                               for row in owner.get('grounded_facts', [])):
                            continue
                        matched = next((shot for shot in owner.get('visual_sources', [])
                                        if shot.get('shot_id') == sid), None)
                        if (not matched or min(matched['end_seconds'], sources[sid]['end_seconds'])
                                - max(matched['start_seconds'], sources[sid]['start_seconds']) < .06):
                            continue
                        candidates = [matched]
                        destination, destination_index = owner, owner_index
                        break
                if not candidates:
                    ids = fact.get('shot_ids') or []
                    rejected_facts[fact['fact_id']] = (
                        'conflicting_primary_situation' if source.get('supplemental_observation') and
                        any((chunk_index, sid) in primary_claims for sid in ids) else
                        'ambiguous_situation' if any((chunk_index, sid) in ambiguous for sid in ids) else
                        'no_eligible_source_shot')
                    continue
                primary = min(candidates, key=lambda s: float(s['start_seconds']))
                used_facts.add(fact['fact_id'])
                supported_fact = copy.deepcopy(fact)
                supported_fact['shot_ids'] = [s['shot_id'] for s in candidates]
                candidate_sources[fact['fact_id']] = candidates
                atomic.append((float(primary['start_seconds']), float(primary['end_seconds']),
                               primary['shot_id'], destination, supported_fact, primary, destination_index))
    atomic.sort(key=lambda row: (row[0], row[1]))
    for start, end, shot_id, source, fact, primary, chunk_index in atomic:
        previous = events[-1] if events else None
        # situation IDs are clip-local. Never join separate owners solely
        # because another clip reused SIT001.
        owner = str(source.get('evidence_id') or source.get('event_id') or id(source))
        context = source.get('scene_context') or {}
        key = (chunk_index, str(source.get('situation_id') or owner),
               source.get('story_role') == 'ending',
               tuple(_label(context.get(k, '')) for k in ('location', 'time_context', 'goal')))
        same_shot = bool(previous and shot_id == previous['_last_shot'])
        same_run = bool(previous and previous['_situation_key'] == key
                        and (not previous.get('characters') or not source.get('characters')
                             or set(previous['characters']) & set(source['characters']))
                        and start - previous['end_seconds'] <= 30
                        and end - previous['start_seconds'] <= 180)
        if previous and same_run:
            previous['contains_action'] = bool(previous.get('contains_action') or source.get('contains_action'))
            previous['planned_fact_ids'].append(fact['fact_id'])
            previous['observed_facts'].append(copy.deepcopy(fact))
            if not same_shot:
                previous['visual_sources'].append(copy.deepcopy(primary))
            previous['end_seconds'] = max(previous['end_seconds'], end)
            previous['_last_shot'] = shot_id
            previous['characters'] = list(dict.fromkeys(list(previous.get('characters') or [])
                                                        + list(source.get('characters') or [])))
            previous['event'] += ' ' + fact['text']
            previous['narration_focus'] = previous['event']
            continue
        row = copy.deepcopy(source)
        row.update(planned_fact_ids=[fact['fact_id']], observed_facts=[copy.deepcopy(fact)],
                   visual_sources=[copy.deepcopy(primary)],
                   start_seconds=start, end_seconds=end, event=fact['text'],
                   narration_focus=fact['text'], situation_narration=True, source_link_contract_version=1,
                   tts_min_words=6, tts_max_words=120, tts_target_words=45,
                   _situation_key=key, _last_shot=shot_id)
        beat = next((b for b in beats if float(b.get('start_seconds', 0)) <= start
                     < float(b.get('end_seconds', 0))), {})
        row['story_beat_id'] = beat.get('beat_id', f'GB{len(events) + 1:03d}')
        row['story_beat_summary'] = beat.get('summary', '')
        # Keep the director pass' story spine separate from shot-level facts.
        # The writer uses this only as context, while every narrated claim must
        # still bind to an observed visual or dialogue fact.
        row['story_beat_cause'] = beat.get('cause', '')
        row['story_beat_goal'] = beat.get('goal', '')
        row['story_beat_state_before'] = beat.get('state_before', '')
        row['story_beat_state_after'] = beat.get('state_after', '')
        row['story_beat_outcome'] = beat.get('outcome', '')
        events.append(row)
    if single_timeline:
        for index, event in enumerate(events):
            boundary = events[index + 1]['start_seconds'] if index + 1 < len(events) else duration
            end = event['end_seconds']
            extras = sorted((shot for fid in event['planned_fact_ids'] for shot in candidate_sources[fid]),
                            key=lambda shot: shot['start_seconds'])
            known = {shot['shot_id'] for shot in event['visual_sources']}
            for shot in extras:
                start, stop = float(shot['start_seconds']), float(shot['end_seconds'])
                if (shot['shot_id'] not in known and abs(start - end) < .01
                        and stop <= boundary):
                    event['visual_sources'].append(copy.deepcopy(shot))
                    known.add(shot['shot_id'])
                    end = stop
            event['end_seconds'] = end
    for event in events:
        event.pop('_situation_key', None)
        event.pop('_last_shot', None)
        # A split situation must not inherit dialogue from its owner's other
        # appearances on the opposite side of an intervening storyline.
        transcript = []
        for fact in event['observed_facts']:
            for line in fact.get('transcript_evidence') or []:
                if line not in transcript:
                    transcript.append(copy.deepcopy(line))
        event['transcript_evidence'] = transcript
        event['spoken_text'] = ' '.join(line['text'] for line in transcript)
    events.sort(key=lambda e: e['start_seconds'])
    for index, event in enumerate(events):
        previous_beat = events[index - 1].get('story_beat_id') if index else None
        next_beat = events[index + 1].get('story_beat_id') if index + 1 < len(events) else None
        event['story_beat_opening'] = event.get('story_beat_id') != previous_beat
        event['story_beat_closing'] = event.get('story_beat_id') != next_beat
    for i, event in enumerate(events, 1):
        event.update(event_id=f'E{i:04d}', scene_id=f'S{i:04d}')
    if len(events) < (1 if single_timeline else 3):
        raise ValueError('SITUATION_PLAN_INSUFFICIENT_EVIDENCE')
    parts = [events] if single_timeline else [events[len(events) * i // 3:len(events) * (i + 1) // 3] for i in range(3)]
    boundaries = [0.0] + [(parts[i][-1]['end_seconds'] + parts[i + 1][0]['start_seconds']) / 2
                          for i in range(len(parts) - 1)] + [float(duration)]
    counts = [len(p) for p in parts]
    return {'events_by_part': parts, 'boundaries': boundaries,
            'characters': character_registry(outline, chunks),
            'summaries': [' '.join(dict.fromkeys(e['story_beat_summary'] for e in p)) for p in parts],
            'story_beats_by_part': [[] for _ in parts], 'situation_plan_version': 4,
            'confirmed_non_story_shots': blocked,
            'ambiguous_source_shots': [{'chunk_index': ci, 'shot_id': sid} for ci, sid in sorted(ambiguous)],
            'rejected_source_facts': rejected_facts,
            'scene_contract': {'scene_count': len(events), 'part_scene_counts': counts,
                               'target_words': target_words,
                               'part_word_targets': [round(target_words * n / len(events)) for n in counts],
                               'source_event_count': len(events), 'covered_source_event_count': len(events)}}
