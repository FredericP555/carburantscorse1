from datetime import date
import unittest
import pandas as pd
from scripts.import_ufip_manual_20261211 import append_verified, INPUT, load


class ManualUfipRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.supplied = load(INPUT)
        self.baseline = self.supplied.iloc[:15].copy()
        self.baseline = pd.concat([pd.DataFrame({"date": [date(2026, 1, 2)], "rotterdam_eur_l": [0.9]}), self.baseline], ignore_index=True)

    def test_only_five_rows_appended(self):
        result = append_verified(self.baseline, self.supplied)
        self.assertEqual(len(result), len(self.baseline) + 5)
        pd.testing.assert_frame_equal(result.iloc[:len(self.baseline)], self.baseline)

    def test_history_conflict_rejected(self):
        self.supplied.loc[0, "rotterdam_eur_l"] += 0.001
        with self.assertRaises(AssertionError):
            append_verified(self.baseline, self.supplied)

    def test_new_value_conflict_rejected(self):
        self.supplied.loc[19, "rotterdam_eur_l"] += 0.001
        with self.assertRaises(ValueError):
            append_verified(self.baseline, self.supplied)

    def test_missing_observation_rejected(self):
        with self.assertRaises(ValueError):
            append_verified(self.baseline, self.supplied.iloc[:-1])
