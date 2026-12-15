import tempfile
from pathlib import Path
from datetime import date, datetime, timezone, timedelta
import requests
from scripts.fetch_ufip import UfipDownloadError
import json
import unittest
from unittest.mock import patch
import pandas as pd
from scripts import ufip_reference as ref
from scripts import ufip_reference_cycle as c

class ReferenceCycleTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.repo=self.root/"repo"
        self.origin=self.root/"origin.git"
        c.git(self.root,"init","--bare",str(self.origin))
        c.git(self.root,"clone",str(self.origin),str(self.repo))
        self.frame=pd.DataFrame({"date":[date.fromisoformat(x) for x in sorted({ref.START.isoformat(),*ref.ANCHORS,"2026-06-03"})],"rotterdam_eur_l":0.8})
        self.seed=self.root/"seed"
        self.seed.mkdir()
        self.frame.to_csv(self.seed/ref.OBS,index=False)
        ref.expand_daily(self.frame,ref.START,date(2026,6,5)).to_csv(self.seed/ref.DAILY,index=False)
        (self.seed/"official_13_20.meta.json").write_text(json.dumps({"rotterdam":ref.shared_metadata(self.seed/ref.OBS,self.seed/ref.DAILY)}))
        first=self.root/"first"
        ref.prepare("seed",first,None,None,self.seed,"a4c-v2-shared-test")
        entries=[]
        for name in c.FILES:
            blob=c.git(self.repo,"hash-object","-w","--stdin",data=(first/name).read_bytes()).decode().strip()
            entries.append(f"100644 blob {blob}\t{name}\n")
        tree=c.git(self.repo,"mktree",data="".join(entries).encode()).decode().strip()
        self.parent=c.git(self.repo,"-c","user.name=test","-c","user.email=test@example.com","commit-tree",tree,"-m","bootstrap").decode().strip()
        c.git(self.repo,"push","origin",f"{self.parent}:{c.REF}")
        self.out=self.root/"out"

    def test_export_never_requests_ufip_and_does_not_change_ref(self):
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries") as fetch:
            receipt=c.execute("export",self.repo,self.out)
            fetch.assert_not_called()
        self.assertEqual(receipt["reference_commit"],self.parent)
        self.assertEqual(c.head(self.repo),self.parent)

    def test_collect_publishes_before_downstream_failure(self):
        new=pd.concat([self.frame,pd.DataFrame({"date":[date(2026,6,4)],"rotterdam_eur_l":[.81]})],ignore_index=True)
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries",return_value=new) as fetch, patch.object(c,"export",side_effect=RuntimeError("simulated downstream failure")):
            with self.assertRaisesRegex(RuntimeError,"downstream"):
                c.execute("collect",self.repo,self.out,"123/1")
            fetch.assert_called_once()
        sha=c.head(self.repo)
        self.assertNotEqual(sha,self.parent)
        self.assertEqual(c.git(self.repo,"rev-parse",sha+"^").decode().strip(),self.parent)
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries") as fetch:
            receipt=c.execute("export",self.repo,self.out)
            fetch.assert_not_called()
        self.assertEqual(receipt["reference_commit"],sha)
        self.assertEqual(receipt["last_observed"],"2026-06-04")
        self.assertEqual(c.git(self.repo,"ls-remote","--heads","origin","refs/heads/main"),b"")

    def test_no_new_observation_leaves_reference_unchanged(self):
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries",return_value=self.frame) as fetch:
            receipt=c.execute("collect",self.repo,self.out,"123/1")
            fetch.assert_called_once()
        self.assertEqual(receipt["reference_commit"],self.parent)
        self.assertEqual(receipt["collection_status"],"no_new_observations")
        self.assertNotIn("collection_error",receipt)
        self.assertEqual(c.head(self.repo),self.parent)

    def test_temporary_failure_uses_validated_reference_and_flags_incident(self):
        now=datetime(2026,6,13,7,tzinfo=timezone.utc) # target June 12, lag 9
        failure=UfipDownloadError([requests.Timeout("timeout")]*4)
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries",side_effect=failure), patch.object(c,"datetime") as clock:
            clock.now.return_value=now
            receipt=c.execute("collect",self.repo,self.out,"123/1")
        self.assertEqual(receipt["collection_status"],"technical_fallback")
        self.assertEqual(receipt["reference_commit"],self.parent)
        self.assertEqual(receipt["last_observed"],"2026-06-03")
        self.assertIn("failed after 4 attempts",receipt["collection_error"])
        self.assertEqual(json.loads((self.out/"ufip-reference-receipt.json").read_text()),receipt)
        self.assertEqual(c.head(self.repo),self.parent)
        daily=pd.read_csv(self.out/ref.DAILY)
        self.assertFalse(bool(daily.iloc[-1].rotterdam_observed))
        self.assertTrue(bool(daily.iloc[-1].rotterdam_carried))
        self.assertEqual(len(pd.read_csv(self.out/ref.OBS)),len(self.frame))

    def test_fallback_boundary_and_nontechnical_errors(self):
        last=date(2026,6,3)
        ok=UfipDownloadError([requests.ConnectionError("offline"),RuntimeError(c.MISSING_SECTION)])
        self.assertTrue(c.technical_fallback_allowed(ok,last,last+timedelta(days=10)))
        self.assertFalse(c.technical_fallback_allowed(ok,last,last+timedelta(days=11)))
        self.assertFalse(c.technical_fallback_allowed(ok,last,last-timedelta(days=1)))
        for error in (ValueError("Invalid unit"), RuntimeError("UFIP source contract changed: Rotterdam unit is no longer EUR/litre"), requests.exceptions.SSLError("cert"), RuntimeError("unknown")):
            mixed=UfipDownloadError([requests.Timeout("timeout"),error])
            self.assertFalse(c.technical_fallback_allowed(mixed,last,last+timedelta(days=9)))
            with self.subTest(error=error), patch("scripts.ufip_reference.fetch_rotterdam_with_retries",side_effect=mixed), patch.object(c,"datetime") as clock:
                clock.now.return_value=datetime(2026,6,13,7,tzinfo=timezone.utc)
                with self.assertRaises(UfipDownloadError):
                    c.execute("collect",self.repo,self.out,"123/1")
        self.assertEqual(c.head(self.repo),self.parent)
        self.assertFalse((self.out/ref.OBS).exists())

    def test_http_and_exact_missing_contract_classification(self):
        for status,expected in [(429,True),(503,True),(404,False),(403,False)]:
            response=requests.Response()
            response.status_code=status
            self.assertEqual(c.temporary_error(requests.HTTPError(response=response)),expected)
        self.assertTrue(c.temporary_error(RuntimeError(c.MISSING_SECTION)))
        self.assertTrue(c.temporary_error(RuntimeError(f"UFIP source contract unavailable after browser-header retry; first={c.MISSING_SECTION}; retry={c.MISSING_SECTION}")))
        self.assertFalse(c.temporary_error(RuntimeError(f"UFIP source contract unavailable after browser-header retry; first=wrong unit; retry={c.MISSING_SECTION}")))

    def test_bad_history_and_failed_fetch_do_not_publish(self):
        bad=self.frame.copy()
        bad.loc[0,"rotterdam_eur_l"]=.9
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries",return_value=bad):
            with self.assertRaises(ValueError):
                c.execute("collect",self.repo,self.out,"123/1")
        with patch("scripts.ufip_reference.fetch_rotterdam_with_retries",side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                c.execute("collect",self.repo,self.out,"123/1")
        self.assertEqual(c.head(self.repo),self.parent)

    def test_workflow_order_and_no_downstream_trigger(self):
        root=Path(__file__).resolve().parents[1]/".github/workflows"
        w=(root/"update-weekly.yml").read_text()
        self.assertLess(w.index("ufip_reference_cycle.py collect"),w.index("Prefetch official annual ZIPs"))
        self.assertLess(w.index("ufip_reference_cycle.py collect"),w.index("Build C1 V2 candidate"))
        self.assertIn("recovery_only:",w)
        retry=(root/"retry-ufip.yml").read_text()
        self.assertLess(retry.index("ufip_reference_cycle.py export"),retry.index("ufip_reference_cycle.py collect"))
        self.assertNotIn("  push:",retry)
        self.assertIn("group: c1-main-writers",retry)
        self.assertIn('if [ "$active" -gt 0 ]',retry)

if __name__=="__main__":
    unittest.main()
