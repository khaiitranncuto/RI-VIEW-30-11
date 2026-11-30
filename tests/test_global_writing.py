import copy
import json
import unittest

from global_writing import global_writing_plan, limit_terminal_ending, limit_timeline_events
from evidence_writer import build_sentence_plan, writing_batches, write_batch
from narrative_contract import allocate_sentences, sentences
from recap_pipeline import build_part_story_context, coerce_single_part_response, merge_single_part_responses
from source_grounded_writer import is_source_grounded


class GlobalWritingTests(unittest.TestCase):
    def test_merge_preserves_locked_scene_when_another_scene_uses_visual_fallback(self):
        response = json.dumps({"parts": [{"scenes": [
            {"scene_id": "S0001", "start": "00:00.00", "end": "00:06.00",
             "grounded_plan_locked": True, "planned_fact_ids": ["F1"]},
            {"scene_id": "S0002", "start": "00:06.00", "end": "00:12.00",
             "visual_alignment_errors": ["missing_valid_verdict"]},
        ]}]})

        merged = merge_single_part_responses([response], [0, 12], 40, single_timeline=True)

        self.assertEqual(len(merged["parts"]), 1)
        self.assertEqual(merged["parts"][0]["scenes"], json.loads(response)["parts"][0]["scenes"])

    def plan(self):
        events = [dict(event_id=f'E{i:04d}', scene_id=f'S{i:04d}',
            start_seconds=(i - 1) * 12, end_seconds=(i - 1) * 12 + 6,
            sentence_quota=1, grounded_plan_locked=True, situation_narration=True,
            source_link_contract_version=1, characters=[],
            observed_facts=[dict(fact_id=f'F{i}', text='Nobita mở cửa.',
                shot_ids=[f'SHOT_{i:06d}'], evidence_kind='visual')],
            visual_sources=[dict(shot_id=f'SHOT_{i:06d}', fact_ids=[f'F{i}'],
                start_seconds=(i - 1) * 12, end_seconds=(i - 1) * 12 + 6)]) for i in range(1, 8)]
        return dict(events_by_part=[events[:2], events[2:4], events[4:]], boundaries=[0, 24, 48, 84],
            summaries=['Đầu truyện', 'Giữa truyện', 'Cuối truyện'], story_beats_by_part=[[], [], []],
            characters=[], sentence_contract={'target_count': 7},
            scene_contract=dict(scene_count=7, target_words=140, part_scene_counts=[2, 2, 3]))

    def test_old_plan_becomes_one_timeline_without_changing_events_or_quotas(self):
        plan = self.plan()
        original = copy.deepcopy(plan)
        result = global_writing_plan(plan)
        self.assertEqual(result['boundaries'], [0, 84])
        self.assertEqual(len(result['events_by_part']), 1)
        self.assertEqual(result['events_by_part'][0], sum(plan['events_by_part'], []))
        self.assertEqual(result['scene_contract']['part_word_targets'], [140])
        self.assertEqual(result['summaries'], original['summaries'])
        self.assertEqual(global_writing_plan(result), result)
        self.assertEqual(plan, original)

    def test_short_timeline_uses_source_order_and_ignores_importance(self):
        plan = global_writing_plan(self.plan())
        plan.update(timeline_only_narration=True, situation_plan_version=4,
                    evidence_capacity_policy='distinct_facts')
        events = plan['events_by_part'][0]
        events[1].update(story_role='climax', story_beat_detail='detailed')
        shortened = limit_timeline_events(plan, 3)
        allocated = allocate_sentences(shortened, 3, 61)
        rows = allocated['events_by_part'][0]
        self.assertEqual([row['event_id'] for row in rows], ['E0001', 'E0003', 'E0005'])
        self.assertEqual([event_id for row in rows for event_id in row['combined_event_ids']],
                         [event['event_id'] for event in events])
        self.assertEqual([row['tts_target_words'] for row in rows], [20, 20, 21])
        from narration_units import plan_narration_units
        locked = plan_narration_units(allocated)
        for row in locked['events_by_part'][0]:
            slot = row['sentence_slots'][0]
            self.assertEqual(len(slot['shot_ids']), len(row['combined_event_ids']))

    def test_aftermath_reserves_at_most_three_single_sentence_events(self):
        plan = global_writing_plan(self.plan())
        plan.update(timeline_only_narration=True, situation_plan_version=4,
                    evidence_capacity_policy='distinct_facts')
        events = plan['events_by_part'][0]
        events[2]['story_role'] = 'climax'
        for event in events[3:]:
            event['story_role'] = 'ending'
        brief = limit_terminal_ending(plan)
        compressed = limit_timeline_events(brief, 4)
        allocated = allocate_sentences(compressed, 4, 80)['events_by_part'][0]
        self.assertIn('E0003', allocated[0]['combined_event_ids'])
        self.assertEqual([row['event_id'] for row in allocated[1:]], ['E0005', 'E0006', 'E0007'])
        self.assertTrue(all(row['brief_ending'] and row['sentence_quota'] == 1
                            for row in allocated[1:]))

    def test_final_action_survives_aftermath_limit(self):
        plan = global_writing_plan(self.plan())
        events = plan['events_by_part'][0]
        for event in events[2:]:
            event['story_role'] = 'ending'
        events[2]['contains_action'] = True
        result = limit_terminal_ending(plan)['events_by_part'][0]
        self.assertIn('E0003', [row['event_id'] for row in result])
        self.assertFalse(result[2].get('brief_ending'))
        self.assertEqual(sum(bool(row.get('brief_ending')) for row in result), 3)

    def test_groups_merge_directly_to_one_timeline_and_resume_without_generation(self):
        plan = build_sentence_plan(global_writing_plan(self.plan()))
        context = build_part_story_context(plan, 1)
        events = context['required_events']
        # Context uses formatted global times because the only offset is zero.
        for e in events:
            for s in e['visual_sources']:
                from semantic_visuals import seconds
                s['start_seconds'], s['end_seconds'] = seconds(s['start']), seconds(s['end'])
        rows, calls = [], []
        for batch in writing_batches(events, max_sentences=2):
            def generate(missing, prompt):
                calls.append([e['event_id'] for e in missing])
                return json.dumps({'scenes': [dict(event_id=e['event_id'], paragraph='Nobita mở cửa.',
                    sentence_evidence=[dict(fact_ids=[e['observed_facts'][0]['fact_id']], evidence_kind='visual')])
                    for e in missing]})
            drafts = []
            bound = write_batch(batch, context, generate, save=lambda d: drafts.extend(d))
            def forbidden(*_):
                self.fail('Validated saved groups must not be generated again')
            self.assertEqual(write_batch(batch, context, forbidden, candidates=drafts), bound)
            rows.extend(bound)
        self.assertEqual(len(calls), 4)
        response = coerce_single_part_response(json.dumps({'scenes': rows}), 1, 84, 140,
            locked_event_by_id={e['event_id']: e for e in events})
        merged = merge_single_part_responses([response], [0, 84], 140, single_timeline=True)
        self.assertEqual(len(merged['parts']), 1)
        scenes = merged['parts'][0]['scenes']
        self.assertEqual([s['scene_id'] for s in scenes], [f'S{i:04d}' for i in range(1, 8)])
        self.assertEqual(sum(len(sentences(s['tts'])) for s in scenes), 7)
        self.assertTrue(all(is_source_grounded(s) for s in scenes))
        self.assertEqual(scenes[-1]['locked_visual_shots'][0]['start_seconds'], 72)
