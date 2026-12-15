"""Optional, non-blocking C1 -> C2 reconciliation signal. No credentials in output."""
from __future__ import annotations

import os
import re
import subprocess

TAG = re.compile(r"a4c-v2-shared-\d{8}T\d{6}Z-[1-9]\d*")
COMMAND = ("gh", "workflow", "run", "retry-after-c1.yml", "--repo",
           "FredericP555/carburantscorse2", "--ref", "main")


def notify(tag, token, runner=subprocess.run):
    if not TAG.fullmatch(tag):
        return "invalid-release"
    if not token:
        return "missing-token"
    # No automatic retry of POST: acceptance can be ambiguous. Cloudflare
    # remains the independent recovery path; never block C1 publication.
    try:
        result = runner([*COMMAND, "-f", f"source_release={tag}"],
                        env={**os.environ, "GH_TOKEN": token},
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return "dispatch-unconfirmed"
    return "accepted" if result.returncode == 0 else "dispatch-unconfirmed"


def main():
    tag = os.environ.get("C1_RELEASE_TAG", "")
    status = notify(tag, os.environ.get("GH_TOKEN", ""))
    if status == "accepted":
        print(f"C2 reconciliation request accepted for {tag}; completion is not yet proven.")
    else:
        print(f"::warning title=C2 synchronization::{status}; Cloudflare follow-up remains active.")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            out.write(f"\n- C2 direct synchronization request: {status}\n")


if __name__ == "__main__":
    main()
