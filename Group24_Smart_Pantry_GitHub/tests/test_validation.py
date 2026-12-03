import unittest
from tools.validation import trials, score


class ValidationTests(unittest.TestCase):
    def test_empty_observations_are_not_reported_as_accuracy(self):
        with self.assertRaises(ValueError):
            score(trials())

    def test_false_positive_is_counted_as_failed_trial(self):
        rows=trials()
        for row in rows:
            row['observed_delta_items']=row['expected_delta_items']
            row['observed_events']=row['expected_events']
        rows[4]['observed_events']=1
        result=score(rows)
        self.assertEqual(result['trials'],100)
        self.assertEqual(result['accuracy_percent'],99)
        self.assertEqual(result['extra_events'],1)
