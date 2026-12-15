from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock
from scripts.notify_c2 import notify, COMMAND

TAG="a4c-v2-shared-20261214T061232Z-1"
ROOT=Path(__file__).resolve().parents[1]

class NotifyC2Tests(unittest.TestCase):
    def test_explicit_reconciliation_not_full_update(self):
        runner=Mock(return_value=Mock(returncode=0))
        self.assertEqual(notify(TAG,"test-only-token",runner),"accepted")
        runner.assert_called_once()
        args,kw=runner.call_args
        self.assertEqual(args[0],[*COMMAND,"-f",f"source_release={TAG}"])
        self.assertEqual(kw["env"]["GH_TOKEN"],"test-only-token")
        self.assertIn("retry-after-c1.yml",args[0])
        self.assertNotIn("test-only-token",args[0])

    def test_bad_release_or_missing_token_no_dispatch(self):
        runner=Mock()
        self.assertEqual(notify("arbitrary", "test-token", runner),"invalid-release")
        self.assertEqual(notify(TAG,"",runner),"missing-token")
        runner.assert_not_called()

    def test_failure_is_nonblocking_and_not_retried(self):
        for result in (Mock(returncode=1), subprocess.TimeoutExpired("gh",30), OSError("offline")):
            runner=Mock(side_effect=result if isinstance(result,Exception) else None,
                        return_value=result)
            self.assertEqual(notify(TAG,"test-token",runner),"dispatch-unconfirmed")
            runner.assert_called_once()

    def test_production_only_opt_in_after_release(self):
        w=(ROOT/".github/workflows/update-weekly.yml").read_text()
        start=w.index("name: Publish validated C1 V2 shared release")
        stop=w.index("name: Notify C2 of validated C1 release")
        audit=w.index("name: Upload C1 weekly audit")
        self.assertLess(start,stop)
        self.assertLess(stop,audit)
        self.assertIn('echo "tag=$tag" >> "$GITHUB_OUTPUT"',w[start:stop])
        guard=w[stop:audit]
        for x in ("steps.shared_release.outcome == 'success'","steps.shared_release.outputs.tag != ''",
                  "github.repository == 'FredericP555/carburantscorse1'",
                  "github.ref_name == github.event.repository.default_branch",
                  "vars.C2_SYNC_ENABLED == 'true'", "secrets.C2_DISPATCH_TOKEN"):
            self.assertIn(x,guard)
        self.assertNotIn("scripts.notify_c2",(ROOT/".github/workflows/validate-data.yml").read_text())

if __name__=="__main__":
    unittest.main()
