import json
from datetime import date, datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from a4c_common.ufip import expand_daily
from scripts.ufip_reference import (START, ANCHORS, OBS, DAILY, MANIFEST,
    prepare, verify, compare_history, read_observed, select_release_tag)
from scripts.rotterdam_corse_shared_v2 import shared_metadata
from scripts.fetch_ufip import CALIBRATION_HISTORY_START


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

    def test_live_append_without_history_change(self):
        old = self.bootstrap()
        new = pd.concat([self.frame, pd.DataFrame({"date": [date(2026, 6, 4)], "rotterdam_eur_l": [.81]})], ignore_index=True)
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries", return_value=new) as fetch:
            out = self.root / "live"
            self.assertTrue(prepare("live", out, old, "a"*40, run="123/1"))
            self.assertEqual(fetch.call_args.args[0], START)
        self.assertEqual(verify(out)["last_observed"], "2026-06-04")
        self.assertEqual(verify(out)["source"]["kind"], "ufip-live")

    def test_year_rollover_seed_retains_early_history(self):
        old = self.bootstrap()
        new = pd.concat([self.frame[self.frame.date >= CALIBRATION_HISTORY_START],
                         pd.DataFrame({"date": [CALIBRATION_HISTORY_START, date(2027, 1, 4)],
                                       "rotterdam_eur_l": [.79, .81]})], ignore_index=True).sort_values("date")
        new.to_csv(self.src / OBS, index=False)
        expand_daily(new, CALIBRATION_HISTORY_START, date(2027, 1, 4)).to_csv(self.src / DAILY, index=False)
        (self.src / "official_13_20.meta.json").write_text(json.dumps({"rotterdam": shared_metadata(self.src / OBS, self.src / DAILY)}))
        with patch("scripts.ufip_reference.datetime") as clock:
            clock.now.return_value = datetime(2027, 1, 5, tzinfo=timezone.utc)
            out = self.root / "rollover"
            self.assertTrue(prepare("seed", out, old, "a"*40, self.src, "a4c-v2-shared-2027-test"))
            self.assertEqual(verify(out)["first_observed"], "2026-01-01")
            self.assertEqual(verify(out)["last_observed"], "2027-01-04")
            self.assertEqual(compare_history(read_observed(old), read_observed(out)), 2)
            with self.assertRaises(ValueError):
                prepare("seed", self.root / "no-prior", None, None, self.src, "a4c-v2-shared-2027-test")

    def test_reject_false_observation_flag(self):
        frame = pd.read_csv(self.src / DAILY)
        frame.loc[1, "rotterdam_observed"] = True
        frame.to_csv(self.src / DAILY, index=False)
        with self.assertRaises(AssertionError):
            self.bootstrap()


class AutomaticSeedTests(unittest.TestCase):
    @staticmethod
    def release(tag, published="2026-12-14T21:48:20Z", draft=False, pre=False):
        return {"tagName": tag, "publishedAt": published,
                "isDraft": draft, "isPrerelease": pre}

    def test_select_latest_published_production_release(self):
        old = "a4c-v2-shared-20261214T061232Z-49224536804"
        latest = "a4c-v2-shared-20261214T214817Z-49400166484"
        rows = [self.release(latest), self.release(old, "2026-12-14T06:12:37Z"),
                self.release("a4c-v2-shared-20261215T010000Z-49400166485",
                             "2026-12-15T01:00:00Z", draft=True),
                self.release("a4c-v2-shared-20261215T020000Z-49400166486",
                             "2026-12-15T02:00:00Z", pre=True),
                self.release("unrelated-release", "2026-12-15T03:00:00Z"),
                self.release("a4c-v2-shared-20261215T040000Z-49400166487", None)]
        self.assertEqual(select_release_tag(rows), latest)
        self.assertEqual(select_release_tag(list(reversed(rows))), latest)

    def test_no_valid_release_is_rejected(self):
        for rows in ([], [self.release("other")],
                     [self.release("a4c-v2-shared-20261214T214817Z-49400166484", "invalid")],
                     [self.release("a4c-v2-shared-20261214T214817Z-49400166484", "2026-12-14T21:48:20")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                select_release_tag(rows)

    def test_workflow_automatic_seed_is_isolated_and_guarded(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / ".github/workflows/ufip-reference.yml").read_text()
        self.assertIn('workflows: ["Update fuel observatory weekly"]', text)
        self.assertIn("types: [completed]", text)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", text)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", text)
        self.assertIn("github.event.workflow_run.path == '.github/workflows/update-weekly.yml'", text)
        self.assertIn("github.event.workflow_run.event == 'workflow_dispatch'", text)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.mode || 'seed'", text)
        self.assertIn("github.event_name != 'pull_request' && needs.prepare.outputs.changed == 'true'", text)
        self.assertIn('git push origin "$commit:refs/heads/$REF_BRANCH"', text)
        self.assertNotIn("  schedule:", text)
        self.assertNotIn("gh workflow run", text)
        self.assertNotIn("gh release create", text)
        self.assertNotIn("pages: write", text)
        self.assertNotIn("git push --force", text)
