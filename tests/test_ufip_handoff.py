from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from a4c_common.ufip import expand_daily
from scripts.fetch_ufip import default_start
from scripts.ufip_handoff import DAILY, OBSERVED, MANIFEST, seal, verify


class UfipHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.now = datetime(2026, 12, 14, 16, 17, tzinfo=timezone.utc)
        self.tag = "a4c-v2-shared-test"
        observed = pd.DataFrame({
            "date": [date(2026, 12, d) for d in (7, 8, 9, 10, 11)],
            "rotterdam_eur_l": [.869, .855, .839, .823, .814],
        })
        observed.to_csv(self.directory / OBSERVED, index=False)
        expand_daily(observed, default_start(self.now.date()), self.now.date()).to_csv(
            self.directory / DAILY, index=False
        )

    def seal(self):
        seal(self.directory, self.tag, "123", "1", self.now)

    def verify(self, tag=None, run="123", attempt="1", now=None):
        verify(self.directory, tag or self.tag, run, attempt, now or self.now)

    def test_validated_snapshot_survives_ufip_outage(self):
        self.seal()
        with patch("requests.sessions.Session.request", side_effect=RuntimeError("UFIP unavailable")):
            self.verify(now=self.now + timedelta(minutes=2))

    def test_missing_manifest_rejected(self):
        with self.assertRaises(FileNotFoundError):
            self.verify()

    def test_changed_observation_rejected(self):
        self.seal()
        p = self.directory / OBSERVED
        p.write_text(p.read_text().replace("0.869", "0.969"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()

    def test_wrong_release_run_attempt_rejected(self):
        self.seal()
        for kwargs in ({"tag": "a4c-v2-shared-new"}, {"run": "124"}, {"attempt": "2"}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "identity"):
                self.verify(**kwargs)

    def test_stale_snapshot_rejected(self):
        self.seal()
        with self.assertRaisesRegex(ValueError, "Expired"):
            self.verify(now=self.now + timedelta(hours=13))
        with self.assertRaisesRegex(ValueError, "production day"):
            self.verify(now=self.now + timedelta(hours=8))

    def test_inconsistent_daily_csv_rejected_before_seal(self):
        p = self.directory / DAILY
        p.write_text(p.read_text().replace("0.869", "0.969"))
        with self.assertRaises(AssertionError):
            self.seal()
        self.assertFalse((self.directory / MANIFEST).exists())

    def test_missing_csv_rejected(self):
        self.seal()
        (self.directory / DAILY).unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
