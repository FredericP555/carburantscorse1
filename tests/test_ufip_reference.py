import json
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from a4c_common.ufip import expand_daily
from scripts.ufip_reference import (START, ANCHORS, OBS, DAILY, MANIFEST,
    prepare, verify, compare_history, read_observed)
from scripts.rotterdam_corse_shared_v2 import shared_metadata


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        days = sorted({START.isoformat(), *ANCHORS, "2026-06-03"})
        self.frame = pd.DataFrame({"date": [date.fromisoformat(d) for d in days],
                                   "rotterdam_eur_l": [0.8] * len(days)})
        self.write_source(self.frame)

    def write_source(self, frame):
        frame.to_csv(self.src / OBS, index=False)
        expand_daily(frame, START, date(2026, 6, 5)).to_csv(self.src / DAILY, index=False)
        meta = shared_metadata(self.src / OBS, self.src / DAILY)
        (self.src / "official_13_20.meta.json").write_text(json.dumps({"rotterdam": meta}))

    def bootstrap(self):
        out = self.root / "reference"
        self.assertTrue(prepare("seed", out, None, None, self.src, "a4c-v2-shared-test"))
        return out

    def test_seed_exact_bytes_and_no_network(self):
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries") as fetch:
            out = self.bootstrap()
            fetch.assert_not_called()
        for name in (OBS, DAILY):
            self.assertEqual((self.src / name).read_bytes(), (out / name).read_bytes())
        self.assertEqual(verify(out)["last_observed"], "2026-06-03")

    def test_reject_corrupted_reference(self):
        out = self.bootstrap()
        with (out / OBS).open("a") as f:
            f.write("\n")
        with self.assertRaises(ValueError):
            verify(out)

    def test_reject_release_digest(self):
        meta = json.loads((self.src / "official_13_20.meta.json").read_text())
        meta["rotterdam"]["observed_sha256"] = "0" * 64
        (self.src / "official_13_20.meta.json").write_text(json.dumps(meta))
        with self.assertRaises(ValueError):
            self.bootstrap()

    def test_reject_history_loss_and_revision(self):
        old = read_observed(self.src)
        with self.assertRaises(ValueError):
            compare_history(old, old.iloc[1:].copy())
        new = old.copy()
        new.loc[0, "rotterdam_eur_l"] = .9
        with self.assertRaises(ValueError):
            compare_history(old, new)

    def test_append_and_no_change(self):
        old = self.bootstrap()
        parent = "a" * 40
        self.assertFalse(prepare("seed", self.root / "same", old, parent, self.src, "a4c-v2-shared-test"))
        new = pd.concat([self.frame, pd.DataFrame({"date": [date(2026, 6, 4)], "rotterdam_eur_l": [.81]})], ignore_index=True)
        self.write_source(new)
        out = self.root / "next"
        self.assertTrue(prepare("seed", out, old, parent, self.src, "a4c-v2-shared-test2"))
        self.assertEqual(verify(out)["previous_commit"], parent)
        self.assertEqual(verify(out)["observation_count"], len(new))

    def test_reject_lost_calibration(self):
        self.write_source(self.frame[self.frame.date != date(2026, 5, 20)])
        with self.assertRaises(ValueError):
            self.bootstrap()

    def test_no_live_before_seed(self):
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries") as fetch:
            with self.assertRaises(ValueError):
                prepare("live", self.root / "live", None, None, run="123/1")
            fetch.assert_not_called()

    def test_live_failure_leaves_reference_intact(self):
        old = self.bootstrap()
        snapshot = {p.name: p.read_bytes() for p in old.iterdir()}
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries", side_effect=RuntimeError("source unavailable")):
            with self.assertRaises(RuntimeError):
                prepare("live", self.root / "live", old, "a"*40, run="123/1")
        self.assertEqual(snapshot, {p.name: p.read_bytes() for p in old.iterdir()})

    def test_reject_false_observation_flag(self):
        frame = pd.read_csv(self.src / DAILY)
        frame.loc[1, "rotterdam_observed"] = True
        frame.to_csv(self.src / DAILY, index=False)
        with self.assertRaises(AssertionError):
            self.bootstrap()
