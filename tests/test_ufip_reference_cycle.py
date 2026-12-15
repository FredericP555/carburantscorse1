import tempfile
from pathlib import Path
from datetime import date, datetime, timezone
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
        self.assertEqual(c.head(self.repo),self.parent)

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
