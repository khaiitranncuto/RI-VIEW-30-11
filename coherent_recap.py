"""Kể theo dàn ý toàn phim, giữ quota và phục hồi từ bằng chứng đã khóa."""
import copy
import json
import re

WHOLE_FILM_WORDS_PER_IDEA = 24

WHOLE_FILM_EDITORIAL_SCHEMA = {
    'type': 'object', 'required': ['events', 'gaps'], 'properties': {
        'events': {'type': 'array', 'items': {
            'type': 'object', 'required': ['event_id', 'phase', 'detail', 'ideas'],
            'properties': {
                'event_id': {'type': 'string'},
                'phase': {'type': 'string', 'enum': ['setup', 'development', 'climax', 'resolution', 'ending']},
                'detail': {'type': 'string', 'enum': ['brief', 'normal', 'detailed']},
                'ideas': {'type': 'array', 'items': {
                    'type': 'object', 'required': ['fact_ids', 'purpose'], 'properties': {
                        'fact_ids': {'type': 'array', 'items': {'type': 'string'}},
                        'purpose': {'type': 'string'}}}}}}},
        'gaps': {'type': 'array', 'items': {
            'type': 'object', 'required': ['start_seconds', 'end_seconds', 'question'],
            'properties': {'start_seconds': {'type': 'number'}, 'end_seconds': {'type': 'number'},
                           'question': {'type': 'string'}}}}}}


def editorial_gap_windows(gaps, limit, transcript_for_window, reviewed):
    groups = []
    for gap in gaps:
        start, end = gap['start_seconds'], gap['end_seconds']
        terms = set(re.findall(r'\w{4,}', gap['question'].casefold()))
        windows = []
        left = start
        while left < end:
            right = min(left + 60, end)
            key = (left, right, gap['question'])
            if key not in reviewed:
                transcript = transcript_for_window(left, right)
                matches = terms.intersection(re.findall(r'\w{4,}', transcript.casefold()))
                windows.append((len(matches), key))
            if right == end:
                break
            left += 50
        groups.append([key for _, key in sorted(windows, key=lambda row: -row[0])])
    windows = []
    for index in range(max(map(len, groups), default=0)):
        for group in groups:
            if index < len(group) and group[index] not in windows:
                windows.append(group[index])
                if len(windows) == limit:
                    return windows
    return windows


def whole_film_editorial_plan(plan, outline, target_words, generate, final_review=False):
    from evidence_writer import supported_facts
    from narration_units import _fact_timeline

    cards = []
    events = {event['event_id']: event for group in plan['events_by_part'] for event in group}
    facts = {eid: {fact['fact_id']: fact for fact in supported_facts(event)}
             for eid, event in events.items()}
    for eid, event in events.items():
        cards.append([eid, event['start_seconds'], event['end_seconds'], event.get('story_beat_id'),
                      [[fid, fact['text'], fact['shot_ids']] for fid, fact in facts[eid].items()]])
    prompt = (
        'Bien tap xuong song toan phim truoc khi viet loi. Doc het phim qua dan y va bang chung. '
        'Chi chon nhung event can ke, giu thu tu nguon. Dan y chi dinh huong, khong phai bang chung. '
        'Dung importance, detail_level va recap_order cua dan y de giu thu tu va trong tam da de xuat '
        'khi fact xac nhan; sua lai muc uu tien neu luot xem chi tiet cho thay buoc ngoat quan trong hon. '
        'Phan dau ke gon: chi giu boi canh, quyet dinh khoi dong va manh moi se duoc giai dap. '
        'Gop cac thao tac phu nhu bat ca vao mot y ngan hoac luoc bo. Moi event brief co toi da mot y. '
        'Phan giua uu tien thay doi muc tieu, tro ngai, quyet dinh va buoc ngoat. '
        'O tran cuoi, luoc cac don danh lap lai, giu rieng tro ngai, buoc dao chieu va cach xung dot duoc giai quyet. '
        'Giu rieng cac ket qua khac nhau sau cao trao, vi du giai cuu, chia tay va tro ve, neu nguon xac nhan. '
        'Khong ke credit, logo, montage nhac mo dau hay ket thuc. Bo event khong can ke khoi events. '
        'Moi idea la mot y ke doc lap, purpose ngan gon, fact_ids phai thuoc event va khong dung lai. '
        'Xep ideas theo thu tu nguon. Neu thieu mat xich quan trong, ghi gaps gom khoang video can xem lai '
        'va cau hoi cu the bang tieng Viet. Khong suy dien ket qua tu mot canh dang giao chien. '
        'So tu la muc tieu gan dung cua ban recap, khong chen cu chi de lap day. '
        + ('Da het luot xem bo sung. Chi ghi gaps neu thieu su kien chinh khien mach truyen '
           'khong the hieu dung. Neu da co hanh dong hoac ket qua chinh, ke dung phan co bang chung '
           'va bo chi tiet phu chua xac nhan, chang han cach thuyet phuc hoac cach tap hop lai. '
           if final_review else '')
        + '\n'
        + json.dumps(dict(outline=outline, target_words=target_words,
                          columns=['event_id', 'start', 'end', 'beat', 'facts[id,text,shots]'],
                          events=cards), ensure_ascii=False))
    raw = generate(prompt)
    if not isinstance(raw, dict) or not isinstance(raw.get('events'), list) or not isinstance(raw.get('gaps'), list):
        raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: phản hồi biên tập thiếu dàn sự kiện hoặc danh sách mốc cần xem.')
    gaps = []
    duration = plan['boundaries'][-1]
    for gap in raw['gaps']:
        start, end, question = gap['start_seconds'], gap['end_seconds'], gap['question']
        if not 0 <= start < end <= duration or not question.strip():
            raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: mốc cần xem lại nằm ngoài phim.')
        gaps.append(dict(start_seconds=start, end_seconds=end, question=question.strip()))
    if gaps:
        return None, gaps
    selected = {}
    for row in raw['events']:
        eid = row['event_id']
        phase = row['phase']
        detail = 'brief' if phase == 'setup' else row['detail']
        if eid not in events or eid in selected or not row['ideas']:
            raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: mã sự kiện biên tập sai hoặc trùng.')
        timeline = _fact_timeline(facts[eid], events[eid]['visual_sources'], eid)
        positions = {item[3]: index for index, item in enumerate(timeline)}
        ideas, last = [], -1
        for idea in row['ideas'][:1] if detail == 'brief' else row['ideas']:
            ids = idea['fact_ids']
            if not ids or len(ids) != len(set(ids)) or not set(ids) <= positions.keys() or not idea['purpose'].strip():
                raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: ý kể thiếu dữ kiện nguồn hợp lệ.')
            order = sorted(positions[fid] for fid in ids)
            if order[0] <= last:
                raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: dữ kiện lặp hoặc đảo thứ tự.')
            last = order[-1]
            ideas.append(dict(fact_ids=ids, purpose=idea['purpose'].strip(), role=phase,
                              importance={'brief': 1, 'normal': 2, 'detailed': 3}[detail]))
        event = copy.deepcopy(events[eid])
        ids = {fid for idea in ideas for fid in idea['fact_ids']}
        event.update(story_role=phase, story_beat_detail=detail, sentence_ideas=ideas,
                     observed_facts=[fact for fid, fact in facts[eid].items() if fid in ids],
                     planned_fact_ids=[fid for fid in facts[eid] if fid in ids])
        selected[eid] = event
    if not selected:
        raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: dàn sự kiện rỗng.')
    selected_phases = {event['story_role'] for event in selected.values()}
    for phase in ('climax', 'ending'):
        if any(beat.get('story_role') == phase for beat in outline.get('story_beats', [])) and phase not in selected_phases:
            raise ValueError('WHOLE_FILM_EDITORIAL_INVALID: dàn kể bỏ mất cao trào hoặc phần kết có trong dàn ý.')
    result = copy.deepcopy(plan)
    groups = [[selected[e['event_id']] for e in group if e['event_id'] in selected]
              for group in plan['events_by_part']]
    result['events_by_part'] = groups
    result['duration_driven_narration'] = True
    result['whole_film_editorial'] = True
    result['editorial_story_spine'] = [
        dict(beat=e['event_id'], summary=' '.join(idea['purpose'] for idea in e['sentence_ideas']),
             phase=e['story_role'])
        for group in groups for e in group]
    result['editorial_selection'] = dict(
        omitted_event_ids=[eid for eid in events if eid not in selected],
        selected_capacity=sum(len(e['sentence_ideas']) for e in selected.values()))
    result['scene_contract'].update(scene_count=len(selected), part_scene_counts=[len(g) for g in groups],
                                    covered_source_event_count=len(selected))
    return result, []


def select_whole_film_material(plan, target_words):
    """Use observations from the existing viewing pass to budget the narration."""
    from evidence_writer import supported_facts
    events = [event for group in plan['events_by_part'] for event in group]
    omitted = []
    capacity = 0
    for event in events:
        facts = supported_facts(event)
        selected = [fact for fact in facts if fact.get('editorial_role') != 'detail'
                    or (event.get('story_beat_detail') == 'detailed'
                        and fact.get('story_beat_ids'))]
        if selected:
            keep = {fact['fact_id'] for fact in selected}
            omitted.extend(fact['fact_id'] for fact in facts if fact['fact_id'] not in keep)
            event['observed_facts'] = selected
            event['planned_fact_ids'] = [fact['fact_id'] for fact in selected]
        capacity += min(1, len(facts)) if event.get('story_role') == 'ending' else len(selected or facts)
    requested = max(len(events), round(target_words / WHOLE_FILM_WORDS_PER_IDEA))
    plan['duration_driven_narration'] = True
    plan['editorial_selection'] = {'omitted_fact_ids': omitted, 'selected_capacity': capacity}
    return min(requested, capacity)


def editorial_batches(events, max_facts=24, max_chars=12000):
    """Bound expected output as well as input, including a large single event."""
    batch, count, size = [], 0, 0
    for event in events:
        facts = event.get('observed_facts') or []
        for offset in range(0, len(facts), max_facts):
            fragment = dict(event, observed_facts=facts[offset:offset + max_facts])
            fragment_size = len(json.dumps(fragment['observed_facts'], ensure_ascii=False))
            if batch and (count + len(fragment['observed_facts']) > max_facts
                          or size + fragment_size > max_chars):
                yield batch
                batch, count, size = [], 0, 0
            batch.append(fragment)
            count += len(fragment['observed_facts'])
            size += fragment_size
    if batch:
        yield batch


def editorial_plan(plan, generate):
    """Select narration material before allocating slots; retain source archives."""
    result = copy.deepcopy(plan)
    events = [e for group in result['events_by_part'] for e in group]
    outline = story_outline(result)
    omitted, spine, ideas = set(), [], {}
    pending = [(batch, False) for batch in editorial_batches(events)]
    while pending:
        batch, retried = pending.pop(0)
        cards = [dict(event_id=e['event_id'], context=e.get('scene_context'),
            facts=[{k: f.get(k) for k in ('fact_id', 'text', 'spoken_text')}
                   for f in e.get('observed_facts') or []]) for e in batch]
        request = (
            'BIEN TAP LOI RECAP TOAN PHIM truoc khi viet. Doc outline va facts. '
            'Chon thong tin de nguoi nghe hieu muc tieu, tro ngai, quyet dinh, '
            'thay doi va ket qua. Giu manh moi duoc giai dap ve sau, chi tiet hai '
            'va cam xuc co tac dung. Chi danh dau uu tien thap cho canh phu; '
            'backend chi chot lua chon sau khi kiem tra du ngan sach cau. '
            'Chi omit_fact_ids cho cu chi, di chuyen, phong canh hoac lap y ma bo di '
            'van hieu truyen. Neu chua chac vai tro thi giu. Khong bo manh moi, '
            'quyet dinh, dao chieu hay ket qua. '
            'Tra duplicates=[], omit_fact_ids=[], story_spine=[{event_id, '
            'fact_ids, summary, phase}]. phase la setup, development, climax hoac ending. '
            'climax la cao trao cuoi, uu tien ke chi tiet hon cao trao giua. '
            'ending CHI la doan sau khi xung dot chinh da giai quyet, tom gon toi da. '
            'Khong co dinh ty le. Nhieu cau thi mo rong manh moi, tro ngai, quyet dinh, '
            'dao chieu o giua va cao trao cuoi; it cau thi gom cac buoc cung dien bien. '
            'Moi summary noi ro quan he giua cac dien bien '
            'duoc facts chung minh, danh dau cho chua ro, khong suy doan dong co. '
            'Tra them sentence_ideas=[{event_id,fact_ids,role,purpose,importance}]. '
            'Moi idea la MOT y moi co the viet thanh mot cau, purpose ghi ro can ke '
            'thong tin gi, khong chi ghi nhan role. role dung setup, goal, obstacle, '
            'decision, action, turning_point, clue, payoff, consequence, emotion, humor. '
            'importance tu 1 den 3 theo tac dung voi mach truyen. Khong tach cu chi '
            'vo nghia de tang so y. Manh moi va loi giai phai ghi ro trong purpose. '
            'Tong so cau bat buoc trong sentence_budget la muc tieu phan bo TOAN PHIM, '
            'khong ep moi batch dat tong do, khong loai y can thiet de lam recap ngan hon. '
            'Chi dung event_id va fact_ids trong batch. Tra JSON gon, khong Markdown. '
            'summary va purpose viet ngan, khong chep lai toan bo facts.\n'
            + json.dumps(dict(outline=outline, previous=spine[-3:], events=cards),
                         ensure_ascii=False))
        request += '\n' + json.dumps(dict(sentence_budget=plan.get('required_sentence_count')))
        if retried:
            request += '\nLan truoc JSON bi cat. Chi tra cac truong can thiet, viet ngan va dong du JSON.'
        try:
            response = generate(request)
            if (not isinstance(response, dict)
                    or any(not isinstance(response.get(key, []), list)
                           for key in ('story_spine', 'sentence_ideas', 'omit_fact_ids'))):
                raise ValueError('EDITORIAL_RESPONSE_SCHEMA_INVALID')
        except ValueError as exc:
            if not str(exc).startswith(('VISUAL_WRITING_JSON_INVALID', 'EDITORIAL_RESPONSE_SCHEMA_INVALID')):
                raise
            if len(batch) > 1:
                middle = len(batch) // 2
                children = [batch[:middle], batch[middle:]]
            else:
                facts = batch[0]['observed_facts']
                if len(facts) > 1:
                    middle = len(facts) // 2
                    children = [[dict(batch[0], observed_facts=part)]
                                for part in (facts[:middle], facts[middle:])]
                elif not retried:
                    children = [batch]
                else:
                    raise
            pending[0:0] = [(child, len(child) == 1 and len(child[0]['observed_facts']) == 1)
                            for child in children]
            continue
        known = {e['event_id']: {f['fact_id'] for f in e.get('observed_facts') or []}
                 for e in batch}
        ids = set().union(*known.values())
        rows = response.get('story_spine') or []
        valid = [row for row in rows if isinstance(row, dict)
                 and row.get('event_id') in known and isinstance(row.get('summary'), str)
                 and isinstance(row.get('fact_ids'), list) and row['fact_ids']
                 and all(isinstance(fid, str) for fid in row['fact_ids'])
                 and set(row['fact_ids']) <= known[row['event_id']]]
        for row in response.get('sentence_ideas') or []:
            if (isinstance(row, dict) and row.get('event_id') in known
                    and isinstance(row.get('purpose'), str) and row['purpose'].strip()
                    and isinstance(row.get('fact_ids'), list) and row['fact_ids']
                    and all(isinstance(fid, str) for fid in row['fact_ids'])
                    and set(row['fact_ids']) <= known[row['event_id']]
                    and row.get('role') in {'setup', 'goal', 'obstacle', 'decision', 'action',
                        'turning_point', 'clue', 'payoff', 'consequence', 'emotion', 'humor'}):
                idea = dict(row, importance=row.get('importance') if row.get('importance') in (1, 2, 3) else 1)
                if idea not in ideas.setdefault(row['event_id'], []):
                    ideas[row['event_id']].append(idea)
        protected = {fid for row in valid for fid in row['fact_ids']}
        protected.update(fid for rows in ideas.values() for row in rows for fid in row['fact_ids'])
        omitted.update(fid for fid in response.get('omit_fact_ids') or []
                       if isinstance(fid, str) and fid in ids and fid not in protected)
        spine.extend(valid)
    from evidence_writer import supported_facts
    required = int(plan.get('required_sentence_count') or 0)
    original_facts = {e['event_id']: copy.deepcopy(e.get('observed_facts') or []) for e in events}
    def capacity():
        return sum(1 if e.get('story_role') == 'ending' and supported_facts(e)
                   else len(supported_facts(e)) for e in events)
    for group in result['events_by_part']:
        for event in group:
            phases = [row.get('phase') for row in spine if row['event_id'] == event['event_id']
                      and row.get('phase') in {'setup', 'development', 'climax', 'ending'}]
            if phases:
                event['story_role'] = phases[-1]
            event['sentence_ideas'] = ideas.get(event['event_id'], [])
            event['reserve_facts'] = copy.deepcopy(original_facts[event['event_id']])
            event['low_priority_fact_ids'] = [f['fact_id'] for f in event['reserve_facts']
                                               if f['fact_id'] in omitted]
            event['observed_facts'] = [f for f in event.get('observed_facts') or []
                                       if f['fact_id'] not in omitted]
    restored = set()
    priority = {'climax': 4, 'development': 2, 'setup': 1, 'ending': 0}
    for event in sorted(events, key=lambda e: priority.get(e.get('story_role'), 2), reverse=True):
        if required and capacity() < required:
            for fact in event['reserve_facts']:
                if fact['fact_id'] not in omitted:
                    continue
                event['observed_facts'].append(copy.deepcopy(fact))
                restored.add(fact['fact_id'])
                if capacity() >= required:
                    break
        selected = {f['fact_id'] for f in event['observed_facts']}
        event['observed_facts'] = [copy.deepcopy(f) for f in event['reserve_facts'] if f['fact_id'] in selected]
    for group in result['events_by_part']:
        for event in group:
            event['planned_fact_ids'] = [f['fact_id'] for f in event['observed_facts']]
        group[:] = [e for e in group if e['observed_facts']]
    if not any(result['events_by_part']):
        raise ValueError('EDITORIAL_PLAN_EMPTY')
    result['editorial_story_spine'] = spine
    result['editorial_selection'] = dict(version=2, omitted_fact_ids=sorted(omitted - restored),
        restored_fact_ids=sorted(restored), reserve_fact_count=sum(map(len, original_facts.values())),
        required_sentence_count=required, selected_capacity=capacity())
    contract = result['scene_contract']
    contract['part_scene_counts'] = [len(g) for g in result['events_by_part']]
    contract['scene_count'] = sum(contract['part_scene_counts'])
    return result

NARRATIVE_RULE = (
    'UU TIEN CAO NHAT: chi lam tu nhien CACH DIEN DAT, moi menh de phai co bang chung. '
    'Duoc dung tu dong nghia giu nguyen y, nhu dung giao san ca va dung giao bat ca. '
    'Khong them noi tam, muc dich, danh gia muc do, loi bao truoc hay ket luan tu outline. '
    'Vi du fact "Kukuru dung giao bat ca" chi ho tro "Kukuru dung giao san ca"; '
    'khong ho tro "cau tan huong cuoc song binh yen truoc khi bien co xay ra". '
    'Chi them "nhanh nhen", "tham te", "tui than", "de thoat khoi su kiem soat" '
    'khi bang chung xac nhan dung y do. Neu facts ngan thi viet cau ngan. '
    'target_words chi la uoc tinh; khong them thong tin hoac lap y de du tu. '
    'BIEN TAP RECAP CHO NGUOI CHUA XEM VIDEO. Truoc khi viet, doc mach toan bai va '
    'xac dinh trong doan nay ai dang theo duoi dieu gi, tro ngai nao xuat hien, '
    'hanh dong nao lam thay doi tinh hinh va ket qua dan toi viec gi. '
    'Voi tai lieu/giai thich, theo cau hoi, bang chung va phat hien cua nguon. '
    'Chi dung muc dich, nguyen nhan, ket qua va cam xuc duoc facts hoac loi thoai xac nhan. '
    'Chon chi tiet giup hieu quyet dinh, nguy hiem, bat ngo, hai huoc hoac ket qua; '
    'luoc cac dong tac dung, ngoi, cam do, nhin va di chuyen khi chung khong them y nghia. '
    'Moi chang phai giu du chuoi: nhan vat muon gi, dieu gi can tro, ho quyet dinh lam gi, '
    'va tinh hinh thay doi ra sao. Neu facts chi la nhieu dong tac cung phuc vu mot muc tieu, '
    'co dong thanh mot dien bien; khong bien moi shot thanh mot cau bao cao. '
    'Uu tien thong tin giai thich vi sao su kien tiep theo xay ra va chi tiet duoc goi lai ve sau. '
    'Gom cac chi tiet phu lien quan vao cung mot cau. Doc ca doan nhu dang ke cho mot nguoi nghe, '
    'roi moi gan tung cau vao ID. Moi cau phai day mach ke hoac giai thich thong tin can thiet. '
    'Khi doi tuyen, dinh vi lai nhan vat va viec dang tiep dien; khi quay lai, ke tiep '
    'trang thai da biet cua tuyen do. Tu noi the hien dung quan he, chon theo ngu canh. '
    'Da ro chu the va dien bien thi tiep cau tu nhien. Tranh lap ten o moi cau, '
    'lap "bat ngo", "vo cung", "nhanh chong" va tu tong ket sau moi nhom. '
    'Giong ke gan gui, co nhip ngan dai. Chi binh luan tren thong tin da duoc facts xac nhan. '
    'Khong chep cach dien dat tu video tham khao. '
)


def story_outline(plan):
    if plan.get('editorial_story_spine'):
        return copy.deepcopy(plan['editorial_story_spine'])
    events = [e for group in plan.get('events_by_part') or [] for e in group]
    chapters = []
    for event in events:
        beat = event.get('story_beat_id') or event['event_id']
        if not chapters or chapters[-1]['beat'] != beat:
            chapters.append(dict(
                beat=beat, first_event_id=event['event_id'],
                summary=event.get('story_beat_summary') or event.get('event') or event.get('narration_focus'),
                before=event.get('state_before') or event.get('story_beat_state_before'),
                goal=(event.get('goal') or (event.get('scene_context') or {}).get('goal')
                      or event.get('story_beat_goal')),
                cause=event.get('cause') or event.get('story_beat_cause'),
            ))
        chapters[-1].update(last_event_id=event['event_id'])
        outcome = (event.get('outcome') or event.get('state_after') or event.get('result')
                   or (event.get('story_beat_outcome') if event.get('story_beat_closing') else '')
                   or (event.get('story_beat_state_after') if event.get('story_beat_closing') else ''))
        if outcome:
            chapters[-1]['outcome'] = outcome
        else:
            chapters[-1].setdefault('outcome', '')
    return chapters


def upcoming_story_context(plan):
    events = [event for group in plan.get('events_by_part') or [] for event in group]
    cards = [{
        'event_id': event['event_id'],
        'event': event.get('event') or event.get('narration_focus'),
        'relation': (event.get('transition_contract') or {}).get('relation'),
        'opening': (event.get('transition_contract') or {}).get('current_start_state'),
    } for event in events]
    return {card['event_id']: cards[index + 1:index + 3]
            for index, card in enumerate(cards)}


def story_prompt(events, context, previous=None, error=None):
    if events and all(e.get('event_cluster_writer_version') for e in events):
        from event_cluster_writer import prompt
        return prompt(events, context, previous, error)
    if events and all(e.get('narrative_first_version') for e in events):
        from narrative_first import prompt
        return prompt(events, context, previous, error)
    from flat_writer import flat_prompt
    return (flat_prompt(events, context, previous, error) + NARRATIVE_RULE
            + '\nDAN Y TOAN PHIM, CHI KE PHAN DUOC GIAO: '
            + json.dumps(context.get('whole_story_outline') or [], ensure_ascii=False)
            + '\nViet nhu mot bai recap xuyen suot. Doc dan y toan phim truoc khi viet. '
              'Mo dau gioi thieu chu the va hoan canh bang facts. Moi doan lam ro dien bien '
              'va nguyen nhan/ket qua CHI khi facts xac nhan. Noi tiep doan DA KE, '
              'khong ke lai, khong tu tong ket moi nhom. Moi unit_id dung mot cau ngu phap. '
              'Giu nguyen quota va thu tu. Hinh duoc backend ghep sau khi chot loi ke.')


def one_sentence(text):
    from narrative_contract import sentence_texts
    fragments = sentence_texts(str(text or ''))
    clauses = [re.sub(r'[.!?]+["”’\)]*$', '', fragment).strip()
               for fragment in fragments]
    return ', '.join(c for c in clauses if c) + '.' if any(clauses) else ''


_INFERRED_ASIDE = re.compile(
    r',\s*((?:(?:cậu|cô|hắn|họ|nhóm bạn)\s+)?(?:hiểu rằng|hy vọng|quyết tâm)\b[^,.;!?]*'
    r'|bước chân đầy quyết tâm[^,.;!?]*|báo hiệu (?:một |những )?thử thách[^,.;!?]*'
    r'|tương lai của họ giờ đây[^,.;!?]*)'
    r'|\s+(và thể hiện sự quyết tâm|để trấn an (?:mẹ|bố|bà|ông|cậu|cô)(?: mình)?)'
    r'(?=[,.;!?]|$)', re.IGNORECASE)
def _clean_narration_claims(text, facts):
    from identity_contract import name_in_text
    dialogue = ' '.join(fact.get('spoken_text') or '' for fact in facts)
    return _INFERRED_ASIDE.sub(
        lambda match: match[0] if (name_in_text(match[1] or match[2], dialogue)
                                   or re.search(r'\b(?:rồi|sau đó)\b', match[0], re.I)) else '', text)


WHOLE_FILM_SCHEMA = {
    'type': 'object', 'properties': {'sentences': {'type': 'array', 'items': {
        'type': 'object', 'properties': {'unit_id': {'type': 'string'}, 'text': {'type': 'string'},
            'fact_ids': {'type': 'array', 'items': {'type': 'string'}}},
        'required': ['unit_id', 'text']}}},
    'required': ['sentences'],
}

WHOLE_FILM_REWRITE_SCHEMA = copy.deepcopy(WHOLE_FILM_SCHEMA)
WHOLE_FILM_REWRITE_SCHEMA['properties']['sentences']['items']['properties'].update({
    'source_unit_ids': {'type': 'array', 'items': {'type': 'string'}},
    'bridge_prefix': {'type': 'string'},
})
WHOLE_FILM_REWRITE_SCHEMA['properties']['sentences']['items']['required'].append('source_unit_ids')


def split_story_batch(events):
    """Find the event boundary closest to half the planned narration."""
    cumulative_words = []
    total = 0
    for event in events:
        total += sum(int(unit.get('target_words') or 20) for unit in event['sentence_slots'])
        cumulative_words.append(total)
    cut = min(range(1, len(events)), key=lambda index: abs(2 * cumulative_words[index - 1] - total))
    return events[:cut], events[cut:], cumulative_words[cut - 1]


def _confirmed_subject_names(characters):
    return {c['id']: c['name'] for c in characters or []
            if c.get('id') and c.get('name') and c.get('name_status') == 'confirmed'
            and not c.get('identity_conflict')}


def _whole_film_prompt_fact(fact, subject_names):
    from identity_contract import name_in_text
    row = {key: fact[key] for key in ('fact_id', 'text', 'evidence_kind', 'spoken_text')
           if key in fact}
    name = subject_names.get(fact.get('canonical_subject_id'))
    if name and fact.get('status', 'confirmed') == 'confirmed' and not name_in_text(name, row.get('text')):
        row['text'] = f"[Chủ thể: {name}] {row['text']}"
    if fact.get('status', 'confirmed') == 'confirmed':
        participants = sorted({subject_names[actor_id]
                               for actor_id in fact.get('canonical_actor_ids') or []
                               if actor_id in subject_names})
        if participants:
            row['participants'] = participants
    return row


_OFFICIAL_NAME_RULE = (
    'Viết toàn bộ lời kể bằng tiếng Việt có dấu cho khán giả Việt. '
    'Tên riêng giữ theo cách gọi tiếng Việt đã được xác nhận, nếu có. '
    'Nhãn mô tả vai trò, ngoại hình, quan hệ phải dịch sang tiếng Việt dù nguồn ghi như tên riêng. '
    'Viết “mẹ của Nobita” cho “Nobita’s mom” hoặc “Nobitas Mom”. '
    'Mỗi nhân vật đã xác nhận tên chỉ dùng tên chính thức xuyên suốt lời kể. '
    'Ví dụ, luôn viết Doraemon khi gọi tên nhân vật này. '
    'Nếu nhân vật chưa được xác nhận tên, dùng cách gọi nhất quán dựa trên bằng chứng. '
)


def _evidenced_names(facts, characters, *, official_only=False):
    from identity_contract import names, name_in_text
    from recap_pipeline import localize_character_labels

    confirmed = [fact for fact in facts if fact.get('status', 'confirmed') == 'confirmed']
    participant_ids = {fact.get('canonical_subject_id') for fact in confirmed}
    participant_ids.update(actor_id for fact in confirmed
                           for actor_id in fact.get('canonical_actor_ids') or [])
    subject_names = _confirmed_subject_names(characters)
    source = ' '.join(f"{fact.get('text') or ''} {fact.get('spoken_text') or ''}"
                      for fact in confirmed)
    source += ' ' + localize_character_labels(source)
    allowed = set()
    for person in characters or []:
        official_name = subject_names.get(person.get('id'))
        forms = {form for form in names(person)
                 if (official_name and person.get('id') in participant_ids) or name_in_text(form, source)}
        allowed.update({official_name} if forms and official_only and official_name else forms)
    return allowed


def _continuity_names(event, facts_by_unit, characters, *, official_only=False):
    """Allow references to the preceding unit inside a grounded situation."""
    context = event.get('scene_context') or {}
    unknown = {'', 'unknown', 'uncertain', 'unspecified', 'không rõ', 'chưa rõ'}
    if (not event.get('situation_narration') or not event.get('situation_id')
            or any(str(context.get(key) or '').strip().casefold() in unknown
                   for key in ('location', 'time_context'))):
        return {}
    return {
        current['unit_id']: _evidenced_names(facts_by_unit[previous['unit_id']], characters,
                                            official_only=official_only)
        for previous, current in zip(event['sentence_slots'], event['sentence_slots'][1:])
    }


def whole_film_prompt(events, context):
    from writer_contract import slots
    slots(events)
    subject_names = _confirmed_subject_names(context.get('characters'))
    regions = []
    total_words = 0
    for event in events:
        units = event['sentence_slots']
        region_words = sum(int(unit.get('target_words') or 20) for unit in units)
        total_words += region_words
        fact_ids = {fid for unit in units for fid in unit['fact_ids']}
        facts_by_id = {fact['fact_id']: fact for fact in event['observed_facts']}
        facts_by_unit = {unit['unit_id']: [facts_by_id[fid] for fid in unit['fact_ids'] if fid in facts_by_id]
                         for unit in units}
        continuity_names = _continuity_names(event, facts_by_unit, context.get('characters'), official_only=True)
        regions.append({
            'region': event['event_id'],
            **({'brief_ending': True} if event.get('brief_ending') else {}),
            'target_words': region_words,
            'source_seconds': [event.get('source_region_start_seconds', units[0]['source_start']),
                               event.get('source_region_end_seconds', units[-1]['source_end'])],
            'situation': event.get('scene_context'),
            'visible_names': event.get('visible_character_names'),
            'mentioned_names': event.get('mentioned_character_names'),
            'combined_fact_groups': event.get('combined_fact_groups'),
            'facts': [_whole_film_prompt_fact(fact, subject_names)
                      for fact in event['observed_facts'] if fact['fact_id'] in fact_ids],
            'units': [dict({key: unit[key] for key in ('unit_id', 'fact_ids', 'target_words', 'max_visual_words',
                                                'target_tts_seconds', 'writing_word_range')
                       if key in unit},
                       allowed_names=sorted(_evidenced_names(
                           facts_by_unit[unit['unit_id']], context.get('characters'), official_only=True)),
                       continuity_names=sorted(continuity_names.get(unit['unit_id'], ()))) for unit in units],
        })
    return (
        _OFFICIAL_NAME_RULE +
        'Ke theo trinh tu: nguyen nhan neu da xac nhan, hanh dong, roi ket qua. '
        'Neu chi biet thu tu thi ke dien bien, khong suy ra nhan qua. '
        'Lượt viết 1: kể độc lập từng tình huống từ facts của tình huống đó. '
        'Câu đầu đi thẳng vào người và hành động hiện tại. Phần nối giữa các tình huống do lượt viết 2 thực hiện. '
        'Moi cau bam target_tts_seconds va target_words. Viet gon, it cho ngat khong can thiet. '
        'Tên của người thực hiện hành động mới phải nằm trong allowed_names và được fact_ids đã chọn hỗ trợ. '
        'Tên trong continuity_names chỉ dùng ở vế mở đầu trước dấu phẩy (Thấy, Khi, Lúc, Trong lúc, Trong khi, Sau khi) '
        'để nhắc lại điều đã được xác nhận ở câu liền trước trong cùng tình huống, hoặc làm người nhận '
        'lời hướng dẫn khi câu trước đã xác nhận hai người đang tương tác. '
        'Neu chua co ten duoc ho tro, giu cach goi ngan gon tu du kien. '
        'Bam writing_word_range neu co. Muc 6 giay la 25 tu, lech toi da 5 tu. '
        'So giay la du kien; khong chen tu dem, lap y hoac them du kien de du tu. '
        'Trong từng tình huống, kể đầy đủ các bước theo thứ tự rồi chia theo ID. '
        'Giữ bước phát hiện, phản ứng và kết quả nếu thiếu một bước sẽ làm người xem '
        'không hiểu bước kế tiếp. Mỗi bước nhìn thấy cần fact_id chỉ đúng hành động đó. '
        'Đọc liền hai câu trước khi chốt: dùng từ nối hoặc vế mở đầu nếu cần làm rõ '
        'câu sau là bước tiếp theo, phản ứng, trở ngại hay kết quả của câu trước. '
        'Kể mục tiêu, trở ngại, bước ngoặt và kết quả theo thứ tự phim. Mỗi câu phát triển một ý mới. '
        'Nếu có combined_fact_groups, câu gộp phải kể các diễn biến theo thứ tự và chọn ít nhất '
        'một fact_id từ mỗi nhóm để mỗi diễn biến có hình. '
        'brief_ending chỉ chốt kết quả trong một câu ngắn. '
        'Với hành động, giữ thứ tự khởi phát, đòn đánh, né hoặc phản công và kết quả trong facts; '
        'dành lời cho từng thay đổi, tránh dùng tính từ để lấp thời lượng. '
        'Dùng cách gọi ngắn mà người xem hiểu. Khi dữ kiện mô tả hành động chung, dùng “cả nhóm” '
        'và bỏ danh sách tên. Khi quan hệ đã rõ, dùng “mẹ” hoặc “mẹ của Nobita” tùy ngữ cảnh. '
        'Chỉ nêu tên riêng khi cần phân biệt vai trò hoặc làm rõ diễn biến. '
        'Chỉ dùng fact_ids của tình huống hiện tại. '
        'Chỉ dùng tên riêng của nhân vật khi bằng chứng được phép cho câu đó xác nhận tên. '
        'Nếu phim chưa xác nhận tên, gọi theo vai trò hoặc đặc điểm có trong bằng chứng, '
        'ví dụ “người tài xế” hoặc “cô y tá”; tuyệt đối không tự đặt tên riêng. '
        'Giữ đúng vai trò và người trong hình. Gọi rõ từng người tham gia bằng tên, vai trò '
        'hoặc đặc điểm có căn cứ. Tránh cách gọi “một người” và nhãn nội bộ. '
        'Đọc spoken_text đúng mốc để hiểu mục đích, quyết định và kết quả. Hình xác nhận hành động; '
        'thoại chỉ xác nhận điều nói rõ. Khi hình chỉ cho thấy kết quả, dùng lời giải thích có căn cứ '
        'trong thoại thay vì đoán cơ chế từ hình. Tránh đoán người nói hay chép thoại. '
        'Tên bảo bối, đồ vật, thiết bị và địa danh viết bằng tiếng Việt, bỏ dấu nháy. '
        'Nếu chưa có tên Việt, mô tả theo dữ kiện đã khóa. '
        f'Mục tiêu phần lời cần viết trong yêu cầu này là {context.get("batch_target_words", total_words)} từ, '
        'không tính JSON và ID. Kể thay đổi của tình huống hiện tại. Vào thẳng truyện. '
        'Dành câu cho nguồn gốc mối nguy, phản đòn và kết quả mới. Tránh kể lại cùng một lần bị đánh. '
        'Trả mỗi unit_id một câu text và fact_ids thực sự dùng, theo thứ tự nguồn. '
        'Giữ từng bước đổi thế và kết quả; gộp cảnh phụ. Nối bằng diễn biến thật, chỉ kể tâm lý có căn cứ.\n'
        + json.dumps({'style': context.get('style'), 'preferences': context.get('custom_prompt'),
                      'regions': regions},
                     ensure_ascii=False, separators=(',', ':')))


def _align_named_subject(line, facts, character_names):
    """Correct an explicit subject when the same action has one clear actor."""
    from identity_contract import name_in_text
    if not character_names or not isinstance(line, str):
        return line
    actor = '|'.join(re.escape(name) for name in character_names)
    pattern = re.compile(r'^\s*(?:[^,.!?]+,\s*)?(?P<name>' + actor
                         + r')\s+(?P<action>\w+\s+\w+)\b', re.I)
    draft = pattern.match(line)
    if not draft:
        return line
    action = ' '.join(draft['action'].casefold().split())
    matches = set()
    for fact in facts:
        if fact.get('evidence_kind', 'visual') != 'visual' or fact.get('status', 'confirmed') != 'confirmed':
            continue
        source_text = str(fact.get('text') or '')
        source = pattern.match(source_text)
        if source and ' '.join(source['action'].casefold().split()) == action and sum(
                name_in_text(name, source_text) for name in character_names) == 1:
            matches.add(source['name'])
    if len(matches) == 1:
        name = next(iter(matches))
        if name.casefold() != draft['name'].casefold() and not name_in_text(name, line):
            return line[:draft.start('name')] + name + line[draft.end('name'):]
    return line


def bind_whole_film_response(raw, events, characters, *, previous_lines=(),
                             repair_language=None, on_language_issue=None, check_visual_words=False,
                             check_pacing=False, bridge_prefixes=None):
    from narrative_contract import words
    from character_identity import unresolved_actor
    from evidence_writer import bind_planned_scenes, localize_quoted_recap_names
    from evidence_writer import require_vietnamese_narration
    from narration_units import unit_response
    from recap_pipeline import vietnamese_narration_issues
    from recap_visual_media import parse_writing_response
    from writer_contract import slots
    expected = slots(events)
    response = parse_writing_response(raw)
    rows = response.get('sentences') if isinstance(response, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('WHOLE_FILM_UNIT_ORDER_INVALID: expected a sentences array')
    by_id = {}
    duplicates = set()
    for row in rows:
        uid = row.get('unit_id')
        uid = uid.strip() if isinstance(uid, str) else ''
        if uid in by_id:
            duplicates.add(uid)
        by_id[uid] = dict(row, unit_id=uid)
    missing = expected.keys() - by_id.keys()
    unexpected = by_id.keys() - expected.keys()
    if missing or unexpected or duplicates:
        raise ValueError(
            f'WHOLE_FILM_UNIT_ORDER_INVALID: missing={sorted(missing)}, '
            f'duplicate={sorted(duplicates)}, unexpected={sorted(unexpected)}')
    rows = [by_id[uid] for uid in expected]
    from identity_contract import names
    from transcript_pipeline import _is_promotional_subtitle
    subject_names = _confirmed_subject_names(characters)
    character_names = sorted({name for character in characters or [] for name in names(character)},
                             key=lambda name: (-len(name), name))
    facts_by_unit = {}
    visual_limits = {}
    pacing_ranges = {}
    for event in events:
        facts = {fact['fact_id']: fact for fact in event['observed_facts']}
        for slot in event['sentence_slots']:
            facts_by_unit[slot['unit_id']] = [facts[fid] for fid in slot['fact_ids']]
            if 'max_visual_words' in slot:
                visual_limits[slot['unit_id']] = slot['max_visual_words']
            if slot.get('writing_word_range'):
                pacing_ranges[slot['unit_id']] = slot['writing_word_range']
    staged = copy.deepcopy(events)
    from narrative_first import bind_response
    for event in staged:
        selected = {}
        changed = False
        for slot in event['sentence_slots']:
            uid = slot['unit_id']
            row = by_id[uid]
            ids = row.get('fact_ids', slot['fact_ids'])
            if (not isinstance(ids, list) or not ids
                    or any(not isinstance(fid, str) or fid not in slot['fact_ids'] for fid in ids)
                    or any(not set(ids).intersection(group)
                           for group in event.get('combined_fact_groups') or [])):
                raise ValueError('WHOLE_FILM_UNIT_EVIDENCE_INVALID:' + uid)
            changed |= ids != slot['fact_ids']
            row['fact_ids'] = ids
            selected[uid] = dict(text=row.get('text'), fact_ids=ids)
            facts_by_unit[uid] = [fact for fact in facts_by_unit[uid] if fact['fact_id'] in ids]
        if changed:
            version = event.pop('narrative_first_version', None)
            bind_response(selected, [event])
            if version is not None:
                event['narrative_first_version'] = version
    for row in rows:
        line = row.get('text')
        facts = facts_by_unit[row['unit_id']]
        if isinstance(line, str):
            line = _clean_narration_claims(line, facts)
        if isinstance(line, str) and (_is_promotional_subtitle(line) or re.match(
            r'^\s*(?:xin chào (?:các bạn|mọi người)|chào mừng (?:các bạn|mọi người)|'
            r'hôm nay chúng ta sẽ (?:cùng )?(?:review|tóm tắt|xem bộ phim)|'
            r'(?:video|tập) này (?:được|do) tài trợ)\b', line, re.I)):
            row['text'] = one_sentence(' '.join(_clean_narration_claims(fact['text'], facts) for fact in facts))
        elif 'text' in row:
            row['text'] = _align_named_subject(line, facts, character_names)
    from identity_contract import name_in_text
    language_repairs = {}
    for row in rows:
        uid, line = row['unit_id'], row.get('text')
        if not isinstance(line, str) or not line.strip():
            continue
        line = localize_quoted_recap_names(line)
        row['text'] = line
        issues = vietnamese_narration_issues(line)
        if not issues:
            continue
        facts = [fact for fact in facts_by_unit[uid]
                 if fact.get('status', 'confirmed') == 'confirmed' and fact.get('text')]
        fallback = localize_quoted_recap_names(one_sentence(
            ' '.join(_clean_narration_claims(fact['text'], facts) for fact in facts)))
        if on_language_issue:
            on_language_issue(uid, issues)
        if not vietnamese_narration_issues(fallback):
            row['text'] = fallback
        else:
            language_repairs[uid] = dict(unit_id=uid, issues=issues, facts=[
                _whole_film_prompt_fact(fact, subject_names) for fact in facts])
    if language_repairs and repair_language:
        from narrative_contract import sentence_texts
        repaired = repair_language(list(language_repairs.values()))
        for uid in language_repairs.keys() & repaired.keys():
            if len(sentence_texts(repaired[uid])) != 1:
                raise ValueError('RECAP_LANGUAGE_INVALID:' + uid + ': expected one sentence')
            by_id[uid]['text'] = repaired[uid]
    for uid in language_repairs:
        require_vietnamese_narration(by_id[uid].get('text'), uid)
    for row in rows:
        if not unresolved_actor(row.get('text')):
            continue
        facts = facts_by_unit[row['unit_id']]
        fallback = one_sentence(' '.join(_clean_narration_claims(fact['text'], facts) for fact in facts
            if fact.get('status', 'confirmed') == 'confirmed' and fact.get('text')))
        if vietnamese_narration_issues(fallback) or unresolved_actor(fallback):
            raise ValueError('WHOLE_FILM_UNIT_EVIDENCE_INVALID:' + row['unit_id']
                             + '; xác định từng nhân vật từ dữ kiện của câu.')
        row['text'] = fallback
    name_issues = {}
    for event_index, event in enumerate(staged):
        continuity_names = _continuity_names(event, facts_by_unit, characters)
        for slot in event['sentence_slots']:
            uid = slot['unit_id']
            facts = facts_by_unit[uid]
            if not any('canonical_subject_id' in f or 'canonical_actor_ids' in f for f in facts):
                continue
            allowed_names = _evidenced_names(facts, characters)
            line = by_id[uid].get('text')
            if not isinstance(line, str):
                continue
            prefix = (bridge_prefixes or {}).get(uid, '')
            if prefix:
                previous = staged[event_index - 1] if event_index else None
                if (slot is not event['sentence_slots'][0]
                        or not line.startswith(prefix) or not prefix.rstrip().endswith(',')
                        or not line[len(prefix):].strip()):
                    raise ValueError('WHOLE_FILM_BRIDGE_INVALID:' + uid)
                previous_facts = [fact for unit in (previous['sentence_slots'] if previous else [])
                                  for fact in facts_by_unit[unit['unit_id']]]
                context_names = _evidenced_names(previous_facts, characters) | allowed_names
                if any(name_in_text(name, prefix) and name not in context_names
                       for name in character_names):
                    raise ValueError('WHOLE_FILM_BRIDGE_INVALID:' + uid)
                relation = (event.get('transition_contract') or {}).get('relation')
                if (re.search(r'\b(?:trong lúc|trong khi|cùng lúc|đồng thời)\b', prefix, re.I)
                        and relation != 'parallel'):
                    raise ValueError('WHOLE_FILM_BRIDGE_RELATION_INVALID:' + uid)
                if re.search(r'\b(?:hôm sau|ngày tiếp theo|ngày hôm sau)\b', prefix, re.I):
                    time_context = str((event.get('scene_context') or {}).get('time_context') or '')
                    if relation != 'time_jump' or not re.search(
                            r'hôm sau|ngày tiếp theo|next (?:day|morning)|following (?:day|morning)|tomorrow',
                            time_context, re.I):
                        raise ValueError('WHOLE_FILM_BRIDGE_RELATION_INVALID:' + uid)
                line = line[len(prefix):].lstrip()
            lead, comma, action = line.partition(',')
            if comma and re.match(r'^\s*(?:thấy|khi|lúc|trong lúc|trong khi|sau khi)\s', lead, re.I):
                allowed_names.update(name for name in continuity_names.get(uid, ())
                                     if not name_in_text(name, action))
            previous_names = continuity_names.get(uid, set())
            for fact in facts:
                subject = subject_names.get(fact.get('canonical_subject_id'))
                if (not subject or subject not in previous_names
                        or fact.get('status', 'confirmed') != 'confirmed'
                        or not re.search(r'\b(?:explains?|instructs?|hướng dẫn|giải thích|chỉ cách)\b',
                                         fact.get('text') or '', re.I)):
                    continue
                for name in previous_names - allowed_names:
                    match = re.match(r'^\s*' + re.escape(subject)
                                     + r'\s+(?:hướng dẫn|giải thích cho|chỉ cho)\s+'
                                     + re.escape(name) + r'\s+cách\b', line, re.I)
                    if match and not name_in_text(name, line[match.end():]):
                        allowed_names.add(name)
            unsupported = [name for name in character_names
                           if name_in_text(name, line) and name not in allowed_names]
            if unsupported:
                fallback = one_sentence(' '.join(
                    _clean_narration_claims(fact['text'], facts) for fact in facts
                    if fact.get('status', 'confirmed') == 'confirmed' and fact.get('text')))
                if (fallback.strip() and not vietnamese_narration_issues(fallback) and not unresolved_actor(fallback)
                        and not any(name_in_text(name, fallback) for name in unsupported)):
                    by_id[uid]['text'] = fallback
                    continue
                name_issues[uid] = 'Cách gọi không có trong bằng chứng đã chọn: ' + ', '.join(unsupported)
    if name_issues:
        raise NarrationNameError(name_issues)
    exceeded = {row['unit_id']: visual_limits[row['unit_id']] for row in rows
                if row['unit_id'] in visual_limits and isinstance(row.get('text'), str)
                and words(row['text']) > visual_limits[row['unit_id']]}
    if check_visual_words and exceeded:
        raise ValueError('NARRATION_UNIT_VISUAL_WORD_LIMIT:' + json.dumps(exceeded))
    if check_pacing:
        off_pace = {row['unit_id']: pacing_ranges[row['unit_id']] for row in rows
                    if row['unit_id'] in pacing_ranges and isinstance(row.get('text'), str)
                    and not pacing_ranges[row['unit_id']][0] <= words(row['text']) <= pacing_ranges[row['unit_id']][1]}
        if off_pace:
            raise ValueError('NARRATION_UNIT_WORD_BAND:' + json.dumps(off_pace))
    prepared = [
        dict(row, event_id=expected[row['unit_id']], text=localize_quoted_recap_names(row['text'])
             if isinstance(row.get('text'), str) else row.get('text')) for row in rows]
    from narrative_contract import sentence_texts
    sentence_issues = {}
    for row in prepared:
        line = row['text']
        count = len(sentence_texts(line)) if isinstance(line, str) else 0
        if count != 1:
            sentence_issues[row['unit_id']] = {'count': count, 'text': line}
    if sentence_issues:
        raise NarrationSentenceError(sentence_issues)
    draft = unit_response({'sentences': prepared}, staged)
    for scene in draft['scenes']:
        if scene.get('format_error'):
            raise ValueError(scene['format_error'])
    scenes = bind_planned_scenes(draft, staged, characters)
    if previous_lines:
        prior = {tuple(re.findall(r'\w+', line.casefold())) for line in previous_lines}
        opening = [proof for scene in scenes for proof in scene['sentence_proofs']][:3]
        for proof in opening:
            if tuple(re.findall(r'\w+', proof['text'].casefold())) in prior:
                raise ValueError('WHOLE_FILM_SEAM_REPEAT:' + proof['unit_id'] + '; ' + proof['text'])
    for event, selected in zip(events, staged):
        event['sentence_slots'] = selected['sentence_slots']
    return scenes


class NarrationSentenceError(ValueError):
    def __init__(self, issues):
        self.issues = issues
        super().__init__('NARRATION_UNIT_ONE_SENTENCE_REQUIRED:' + ', '.join(issues))


class NarrationNameError(ValueError):
    def __init__(self, issues):
        self.name_issues = issues
        super().__init__('WHOLE_FILM_UNIT_EVIDENCE_INVALID:' + '; '.join(
            f'{uid}: {reason}' for uid, reason in issues.items()))


def repair_whole_film_units(raw, events, error, generate, *, characters=(),
                            sentence_issues=None, name_issues=None):
    """Repair identifiable bad or missing units without replacing other rows."""
    from collections import Counter
    from narrative_contract import sentence_texts
    from recap_visual_media import parse_writing_response

    try:
        payload = parse_writing_response(raw)
    except ValueError:
        return None
    rows = payload.get('sentences')
    if not isinstance(rows, list) or any(not isinstance(row, dict) or
            not isinstance(row.get('unit_id'), str) for row in rows):
        return None
    slots = {unit['unit_id']: (event, unit) for event in events for unit in event['sentence_slots']}
    counts = Counter(row['unit_id'] for row in rows if row['unit_id'] in slots)
    code, _, detail = error.partition(':')
    uid = detail.split(';', 1)[0].strip()
    original = {row['unit_id']: row for row in rows if row['unit_id'] in slots}
    if code == 'WHOLE_FILM_UNIT_ORDER_INVALID':
        affected = {uid for uid in slots if counts[uid] != 1}
    elif code == 'NARRATION_UNIT_WORD_BAND':
        affected = slots.keys() & json.loads(detail).keys()
    elif code == 'NARRATION_UNIT_ONE_SENTENCE_REQUIRED' and sentence_issues:
        affected = slots.keys() & sentence_issues.keys()
    elif code == 'WHOLE_FILM_UNIT_EVIDENCE_INVALID' and name_issues:
        affected = slots.keys() & name_issues.keys()
    elif code == 'NARRATION_UNIT_ONE_SENTENCE_REQUIRED' and uid not in slots:
        affected = {unit_id for unit_id, (event, _) in slots.items() if event['event_id'] == uid
                    and len(sentence_texts(original.get(unit_id, {}).get('text') or '')) != 1}
    else:
        affected = {uid} if uid in slots else set()
    if not affected:
        return (json.dumps({'sentences': [original[uid] for uid in slots]}, ensure_ascii=False)
                if code == 'WHOLE_FILM_UNIT_ORDER_INVALID' and len(original) == len(slots) else None)
    ordered = list(slots)
    cards = []
    subject_names = _confirmed_subject_names(characters)
    for index, uid in enumerate(ordered):
        if uid not in affected:
            continue
        event, unit = slots[uid]
        cards.append(dict(unit_id=uid, current=original.get(uid),
                           error=(name_issues[uid] if name_issues else code
                                  if sentence_issues or code == 'NARRATION_UNIT_WORD_BAND' else error),
                           **({'sentence_issue': sentence_issues[uid]} if sentence_issues else {}),
                          word_range=unit.get('writing_word_range'),
                          facts=[_whole_film_prompt_fact(fact, subject_names)
                                 for fact in event['observed_facts']
                                 if fact['fact_id'] in unit['fact_ids']
                                 and fact.get('status', 'confirmed') == 'confirmed'],
                          neighbors=[original.get(other) for other in ordered[max(0, index-1):index+2]
                                     if other != uid]))
    prompt = (_OFFICIAL_NAME_RULE +
              'Sửa đúng các ID được giao. Trả sentences gồm unit_id, text và fact_ids thực sự dùng. '
              'Mỗi ID đúng một câu tiếng Việt, giữ dữ kiện và mạch nối. '
              'Nếu có word_range, đếm từ và giữ trong khoảng khi có đủ dữ kiện; tuyệt đối không thêm dữ kiện. '
              'Khi lỗi báo tên không có căn cứ, bỏ tên đó và kể lại hành động bằng cách gọi '
              'đã có trong dữ kiện. Không đổi sang tên khác theo suy đoán.\n'
              + json.dumps(cards, ensure_ascii=False, separators=(',', ':')))
    try:
        repairs = parse_writing_response(generate(prompt)).get('sentences')
    except ValueError:
        return None
    if (not isinstance(repairs, list) or len(repairs) != len(affected)
            or any(not isinstance(row, dict) or not isinstance(row.get('unit_id'), str) for row in repairs)
            or {row['unit_id'] for row in repairs} != affected):
        return None
    original.update((row['unit_id'], row) for row in repairs)
    if original.keys() != slots.keys():
        return None
    return json.dumps({'sentences': [original[uid] for uid in slots]}, ensure_ascii=False)


def whole_film_edit_evidence(events, outline, *, rewrite=False):
    """Supply the editor with grounded text and boundary relations by unit ID."""
    regions = []
    for event in events:
        units = event['sentence_slots']
        wanted = {fid for unit in units for fid in unit['fact_ids']}
        facts = {fact['fact_id']: (fact['text'] if rewrite else [fact['text'], fact.get('spoken_text') or ''])
                 for fact in event['observed_facts'] if fact['fact_id'] in wanted}
        transition = event.get('transition_contract') or {}
        regions.append({
            'event': event['event_id'],
            'relation': transition.get('relation'),
            'situation': event.get('scene_context'),
            'transition': {key: transition[key] for key in (
                'relation', 'previous_event_id', 'current_event_id',
                'previous_location', 'current_location',
                'previous_time_context', 'current_time_context',
                'semantic_goal', 'evidence_basis', 'forbidden_inferences')
                if key in transition},
            'previous_end_state': {
                'activity_state': (transition.get('previous_end_state') or {}).get('activity_state'),
                'facts': [{key: fact[key] for key in ('fact_id', 'text', 'actor_ids') if key in fact}
                          for fact in (transition.get('previous_end_state') or {}).get('facts', [])[-2:]],
            },
            'opening_unit': units[0]['unit_id'],
            'units': {unit['unit_id']: unit['fact_ids'] for unit in units},
            'facts': facts,
        })
    return (('Facts là điều quan sát đã xác nhận; bản lượt 1 giữ nội dung lời thoại đã kiểm tra.\n'
             if rewrite else 'Mỗi fact gồm [điều quan sát, lời thoại đúng mốc].\n')
            + json.dumps({'story': outline, 'regions': regions},
                         ensure_ascii=False, separators=(',', ':')))

def whole_film_rewrite_prompt(original_prompt, scenes):
    draft = [dict(event_id=scene['event_id'], sentences=[
        dict(unit_id=proof['unit_id'], text=proof['text'], fact_ids=proof['fact_ids'])
        for proof in scene['sentence_proofs']]) for scene in scenes]
    return (
        _OFFICIAL_NAME_RULE
        + 'Lượt viết 2: đọc TOÀN BỘ bản lượt 1 rồi viết lại TOÀN BỘ bài recap liền mạch. '
        'Trả sentences theo thứ tự, đủ mọi unit_id, kể cả câu giữ nguyên. '
        'Mỗi unit_id là một phần lời có hình nguồn đã khóa, mỗi text một câu hoàn chỉnh. '
        'source_unit_ids phải là [unit_id của chính phần đó] để giữ liên kết hình. '
        'Được viết lại cách diễn đạt, kết nối ý trong từng phần, giữ đầy đủ diễn biến và thứ tự nguồn. '
        'Giữ fact_ids của phần đó. Khi nhiều người cùng làm một việc có thể dùng cả nhóm, '
        'nhóm của nhân vật đã được xác nhận, hoặc hai người bạn theo đúng thành phần nguồn. '
        'Đọc từng cặp câu liền nhau trong cả bài, kể cả qua ranh giới tình huống. '
        'Dùng câu trước, previous_end_state và transition để biết việc nào vừa xảy ra '
        'và câu sau phát triển từ đó ra sao. Khi mối liên hệ có bằng chứng, thể hiện ngay '
        'trong câu sau bằng vế nối hoặc từ nối phù hợp với trình tự, phản ứng, trở ngại hay kết quả. '
        'Ví dụ, suy ra được quan hệ từ dữ kiện thì dùng “Thấy vậy” cho phản ứng, '
        '“Nhưng” cho trở ngại, “Vì thế” cho hệ quả. Đa dạng cách nối và đọc lại cả đoạn như lời nói. '
        'Đọc transition ở từng ranh giới: tiếp diễn thì kể tiếp; đổi nơi thì định vị nơi mới; '
        'đổi thời điểm thì nói thời điểm đã xác nhận; quay lại tuyến cũ thì định vị nhóm. '
        'Chỉ dùng trong lúc đó/cùng lúc khi relation=parallel. Chỉ nói hôm sau khi time_context '
        'xác nhận đổi ngày, không suy ra từ thứ tự cảnh. Quan hệ chưa rõ thì giới thiệu nơi hoặc người mới. '
        'Câu đầu mỗi tình huống có thể có bridge_prefix là vế nối ngắn kết thúc bằng dấu phẩy, '
        'nằm nguyên văn ở đầu text. Chỉ phần này được nhắc trạng thái/nhân vật từ tình huống trước '
        'đã được facts và bản lượt 1 của tình huống trước xác nhận. Phần sau prefix chỉ kể hành động của facts hiện tại. '
        'Không có vế nối thì bridge_prefix="". Không suy đoán nhân quả, đồng thời hay hoàn tất hành động. '
        'Rút ý lặp và từ đệm, giữ nhịp kể tự nhiên. Trả JSON sentences, mỗi hàng gồm unit_id, '
        'source_unit_ids, text, fact_ids và bridge_prefix.\n'
        + original_prompt + '\nToàn bộ bản lượt 1:\n'
        + json.dumps(draft, ensure_ascii=False, separators=(',', ':')))


def whole_film_edit_prompt(original_prompt, scenes, target_words=None):
    from narrative_contract import words
    draft = [{'event_id': scene['event_id'], 'sentences': [
        {'unit_id': proof['unit_id'], 'text': proof['text']}
        for proof in scene['sentence_proofs']]} for scene in scenes]
    actual_words = sum(words(scene['tts']) for scene in scenes)
    return (
        _OFFICIAL_NAME_RULE +
        'Biên tập toàn bài dưới đây sau khi đọc từ đầu đến cuối. Chỉ trả các câu cần thay '
        'theo định dạng {"sentences":[{"unit_id":"ID có sẵn","text":"Một câu."}]}. '
        'Giữ thứ tự, số câu và dữ kiện, shot đã giao cho mỗi ID. '
        'Rà ai làm gì, nguyên nhân và kết quả theo hình và spoken_text; bỏ ý lặp, quảng cáo, lời giới thiệu. '
        'Kiểm tra câu cuối vùng trước và câu đầu vùng mới cùng nhau; sửa câu nối '
        'để giữ hành động hoặc quyết định có bằng chứng giải thích bước chuyển. '
        'Khi người nghe đã biết ai đang làm, dùng đại từ phù hợp hoặc lược chủ ngữ; '
        'giữ tên khi chuyển nhân vật hoặc đại từ có thể gây nhầm. '
        'Nhân vật chưa được phim xác nhận tên riêng thì gọi theo vai trò hoặc đặc điểm có trong '
        'bằng chứng; không tự đặt tên riêng. '
        'Ưu tiên sai người, sai kết quả và điểm đổi tuyến; trả tối đa 64 câu sửa. '
        'Sửa câu mở đoạn để báo đang quay lại với ai; bỏ ý lặp trước khi rút bước ngoặt. '
        + (f'Bản hiện có {actual_words} từ, mục tiêu {target_words} từ, chấp nhận ±500 từ. '
           f'Thay đổi ròng mong muốn {target_words - actual_words:+d} từ. '
           'Nếu đã trong khoảng, ưu tiên mạch kể. Khi thiếu từ, khai thác chi tiết có căn cứ; '
           'khi thừa từ, gọn phần lặp và mô tả phụ. Trả danh sách rỗng nếu bài đã đạt.\n'
           if target_words is not None else
           'Chỉ sửa lỗi mạch kể hoặc dữ kiện. Trả danh sách rỗng nếu bài đã đạt.\n')
        + 'Kế hoạch và bằng chứng gốc:\n' + original_prompt
        + '\nBản nháp cần biên tập:\n' + json.dumps(draft, ensure_ascii=False, separators=(',', ':'))
        + '\nChỉ trả những câu đã sửa; mỗi ID xuất hiện tối đa một lần.'
    )


def read_whole_film_edits(raw):
    """Accept intact rows from an interrupted array, without guessing the tail."""
    from recap_visual_media import parse_writing_response
    try:
        return parse_writing_response(raw), False
    except ValueError:
        start = re.match(r'\s*(?:```(?:json)?\s*)?\{\s*"sentences"\s*:\s*\[', raw, re.I)
        if not start:
            raise
        decoder = json.JSONDecoder()
        rows = []
        cursor = start.end()
        while True:
            try:
                row, end = decoder.raw_decode(raw, cursor + len(raw[cursor:]) - len(raw[cursor:].lstrip()))
            except json.JSONDecodeError:
                break
            if not isinstance(row, dict):
                break
            rows.append(row)
            next_item = re.match(r'\s*,', raw[end:])
            if not next_item:
                break
            cursor = end + next_item.end()
        if not rows:
            raise
        return {'sentences': rows}, True


def bind_whole_film_edit(raw, original, events, characters, target_words=None, *, on_partial=None,
                         full_rewrite=False):
    from evidence_writer import localize_quoted_recap_names
    from narrative_contract import words
    from narration_novelty import duplicate_sentences
    draft = {proof['unit_id']: proof for scene in original for proof in scene['sentence_proofs']}
    result, partial = read_whole_film_edits(raw)
    if partial and on_partial:
        on_partial(len(result['sentences']))
    edits = result.get('sentences') if isinstance(result, dict) else None
    if not isinstance(edits, list):
        raise ValueError('WHOLE_FILM_EDIT_SCHEMA_INVALID')
    if full_rewrite and (partial or [edit.get('unit_id') for edit in edits if isinstance(edit, dict)]
                         != list(draft)):
        raise ValueError('WHOLE_FILM_REWRITE_INCOMPLETE')
    if not edits:
        return original
    replacements = {}
    prefixes = {}
    for edit in edits:
        uid = edit.get('unit_id') if isinstance(edit, dict) else None
        if not isinstance(uid, str) or uid not in draft or uid in replacements:
            raise ValueError('WHOLE_FILM_EDIT_UNIT_INVALID')
        replacements[uid] = edit.get('text')
        if full_rewrite:
            if edit.get('source_unit_ids') != [uid]:
                raise ValueError('WHOLE_FILM_REWRITE_SOURCE_INVALID:' + uid)
            prefix = edit.get('bridge_prefix') or ''
            if not isinstance(prefix, str):
                raise ValueError('WHOLE_FILM_BRIDGE_INVALID:' + uid)
            prefixes[uid] = localize_quoted_recap_names(prefix)
    staged = copy.deepcopy(events)
    candidate = bind_whole_film_response(json.dumps({'sentences': [
        {'unit_id': uid, 'text': replacements.get(uid, proof['text']),
         **({'fact_ids': proof['fact_ids']} if proof.get('fact_ids') else {})}
        for uid, proof in draft.items()
    ]}, ensure_ascii=False), staged, characters, bridge_prefixes=prefixes)
    old_duplicates = duplicate_sentences(original)
    if any(issue not in old_duplicates for issue in duplicate_sentences(candidate)):
        raise ValueError('WHOLE_FILM_EDIT_ADDED_DUPLICATION')
    def distance(scenes):
        return max(0, abs(sum(words(scene['tts']) for scene in scenes) - target_words) - 500)
    if target_words is not None and distance(candidate) > distance(original):
        return original
    for event, revised in zip(events, staged):
        event['sentence_slots'] = revised['sentence_slots']
    if full_rewrite:
        from source_grounded_writer import signature
        for scene in candidate:
            for proof in scene['sentence_proofs']:
                uid = proof['unit_id']
                if prefixes[uid] and not proof['text'].startswith(prefixes[uid]):
                    raise ValueError('WHOLE_FILM_BRIDGE_CHANGED:' + uid)
                proof['source_unit_ids'] = [uid]
                proof['bridge_prefix'] = prefixes[uid]
            scene['source_grounded_signature'] = signature(scene)
    return candidate


def recover_events(events, characters=None):
    """Dùng facts của từng slot khi writer hết lượt, không gọi thêm AI."""
    from character_identity import unresolved_actor
    from source_grounded_writer import bind_written_scenes
    result = []
    for event in events:
        facts = {f['fact_id']: f for f in event['observed_facts']}
        units = []
        for slot in event['sentence_slots']:
            ids = slot['fact_ids']
            selected = [facts[fid] for fid in ids]
            text = one_sentence(' '.join(_clean_narration_claims(fact['text'], selected) for fact in selected))
            if unresolved_actor(text):
                raise ValueError('NARRATION_ACTOR_UNRESOLVED:' + slot['unit_id'])
            units.append(dict(text=text, fact_ids=ids,
                visual_id=slot.get('visual_id') or slot['visual_ids'][0],
                visual_ids=slot.get('visual_ids') or [slot['visual_id']],
                shot_ids=slot['shot_ids'], unit_id=slot['unit_id'],
                evidence_kind=facts[ids[0]].get('evidence_kind', 'visual')))
        scene = bind_written_scenes({'scenes': [dict(event_id=event['event_id'], sentences=units)]},
                                    [event], characters)[0]
        scene.update(evidence_sentence_plan_version=1, paragraph_plan_version=2,
                     sentence_slots=copy.deepcopy(event['sentence_slots']),
                     sentence_quota=event['sentence_quota'],
                     continue_on_content_error=True,
                     narration_recovery=dict(method='locked_source_facts', verified=False))
        for index, proof in enumerate(scene['sentence_proofs'], 1):
            proof['slot_id'] = f'{event["event_id"]}_C{index:03d}'
        from source_grounded_writer import signature
        scene['source_grounded_signature'] = signature(scene)
        result.append(scene)
    return result


def restore_locked_structure(payload, locked_payload):
    """Khôi phục scene bị mất hoặc đổi ID sau lượt sửa từ bản đã khóa."""
    from narrative_contract import sentences
    result = copy.deepcopy(locked_payload)
    candidates = {s.get('scene_id'): s for p in payload.get('parts') or []
                  for s in p.get('scenes') or [] if isinstance(s, dict)}
    restored = []
    for part in result.get('parts') or []:
        for index, original in enumerate(part.get('scenes') or []):
            candidate = candidates.get(original.get('scene_id'))
            proofs = candidate.get('sentence_proofs') or [] if candidate else []
            if (candidate and len(proofs) == original.get('sentence_quota', len(original.get('sentence_proofs') or []))
                    and [p.get('unit_id') for p in proofs] ==
                        [p.get('unit_id') for p in original.get('sentence_proofs') or []]
                    and ' '.join(p.get('text', '') for p in proofs) == candidate.get('tts')
                    and all(len(sentences(p.get('text', ''))) == 1
                            for p in proofs)):
                part['scenes'][index] = copy.deepcopy(candidate)
            else:
                restored.append(original.get('scene_id'))
    return result, restored


def story_batches(events, context, max_sentences=24, max_chars=48000, build_prompt=None):
    """Size complete prompts before dispatch, reserving room for live context."""
    from writer_contract import prompt as contract_prompt, slots
    batch = []
    count = 0
    for event in events:
        slots([event])
        candidate = batch + [event]
        size = len(build_prompt(candidate, context) if build_prompt else
                   contract_prompt(story_prompt(candidate, context), candidate))
        if batch and (count + event['sentence_quota'] > max_sentences
                      or size > max_chars - 4000):
            yield batch
            batch, count = [], 0
        batch.append(event)
        count += event['sentence_quota']
    if batch:
        yield batch
