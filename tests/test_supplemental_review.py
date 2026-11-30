import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from supplemental_review import bounded_reviews, merge_review_jobs, verify_json_repair


class SupplementalReviewTests(unittest.TestCase):
    def test_overlaps_and_cached_intervals_are_requested_once(self):
        jobs = [(0, 0, 60, False), (0, 10, 20, False),
                (1, 50, 90, True), (1, 70, 80, False)]
        result = merge_review_jobs(jobs, covered=[(30, 40)])
        intervals = sorted((start, end) for _, start, end, _ in result)
        self.assertTrue(all(b <= c for (_, b), (c, _) in zip(intervals, intervals[1:])))
        self.assertAlmostEqual(sum(b - a for a, b in intervals), 80)
        self.assertTrue(all(b <= 30 or a >= 40 for a, b in intervals))
        self.assertTrue(any(required and start <= 50 < end for _, start, end, required in result))

    def test_long_ranges_are_bounded_without_losing_the_tail(self):
        result = merge_review_jobs([(2, 10, 155, True)])
        self.assertEqual(result, [(2, 10., 70., True), (2, 70., 130., True), (2, 130., 155., True)])

    def test_two_requests_run_together_but_results_stay_ordered(self):
        second_started = threading.Event()
        caller = threading.get_ident()
        def prepare(job):
            self.assertEqual(threading.get_ident(), caller)
            return job
        def fetch(job, prepared):
            if job == 1:
                self.assertTrue(second_started.wait(2))
            if job == 2:
                second_started.set()
            return prepared
        self.assertEqual(list(bounded_reviews([1, 2, 3], prepare, fetch)),
                         [(1, 1, None), (2, 2, None), (3, 3, None)])

    def test_json_repair_accepts_missing_comma_but_rejects_new_facts(self):
        original = '{"events":[{"event":"A" "observations":[]}]}'
        repaired = {'events': [{'event': 'A', 'observations': []}]}
        verify_json_repair(original, repaired)
        repaired['events'][0]['event'] = 'B'
        with self.assertRaisesRegex(ValueError, 'CHANGED_CONTENT'):
            verify_json_repair(original, repaired)

    def test_truncated_response_is_rejected_before_success(self):
        from app import generate_gemini_text_with_recovery
        response = SimpleNamespace(text='{"events":[', usage_metadata=None,
                                   candidates=[SimpleNamespace(finish_reason='MAX_TOKENS')])
        client = SimpleNamespace(models=SimpleNamespace(generate_content=Mock(return_value=response)))
        diagnostics = []
        with self.assertRaisesRegex(ValueError, 'GEMINI_OUTPUT_TRUNCATED'):
            generate_gemini_text_with_recovery(
                client, 'model', ['prompt'], None, 'supplement', max_total_attempts=4,
                reject_truncated_response=True, diagnostic_callback=diagnostics.append)
        self.assertEqual(client.models.generate_content.call_count, 1)
        self.assertNotIn('success', [row['event'] for row in diagnostics])
