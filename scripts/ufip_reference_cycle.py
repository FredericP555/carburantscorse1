#!/usr/bin/env python3
"""Collect once, publish independent reference, then export exact C1 production inputs."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile

import requests

from a4c_common.ufip import expand_daily
from scripts.fetch_ufip import default_start, UfipDownloadError
from scripts.ufip_reference import BRANCH, OBS, DAILY, MANIFEST, prepare, read_observed, verify
from scripts.ufip_handoff import validate_csvs, digest

FILES = (DAILY, OBS, MANIFEST)
REF = "refs/heads/" + BRANCH
MAX_TECHNICAL_FALLBACK_LAG_DAYS = 10
MISSING_SECTION = "UFIP source contract changed: Rotterdam quotation section not found"

def temporary_error(exc: Exception) -> bool:
    # No fallback for certificate failures, explicit semantic changes, malformed
    # exports, history revisions or errors from git/reference verification.
    if isinstance(exc, requests.exceptions.SSLError):
        return False
    if isinstance(exc, (requests.Timeout, requests.ConnectionError)):
        return True
    if isinstance(exc, requests.HTTPError):
        return exc.response is not None and (exc.response.status_code == 429 or
                                              500 <= exc.response.status_code <= 599)
    if type(exc) is RuntimeError:
        return str(exc) in {
            MISSING_SECTION,
            f"UFIP source contract unavailable after browser-header retry; first={MISSING_SECTION}; retry={MISSING_SECTION}",
            "UFIP ufp_token not found in validated custom export form",
        }
    return False

def technical_fallback_allowed(error: UfipDownloadError, last_observed, target) -> bool:
    return bool(error.causes) and all(temporary_error(e) for e in error.causes) and (
        0 <= (target-last_observed).days <= MAX_TECHNICAL_FALLBACK_LAG_DAYS
    )

def record_status(out: Path, receipt: dict, status: str, error: str | None = None) -> dict:
    receipt = dict(receipt, collection_status=status)
    if error is not None:
        receipt["collection_error"] = error
    (out/"ufip-reference-receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print("UFIP collection status:", json.dumps(receipt))
    return receipt


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root, input=data)

def head(root: Path) -> str:
    rows = git(root, "ls-remote", "--heads", "origin", REF).decode().splitlines()
    if len(rows) != 1 or rows[0].split()[1] != REF:
        raise ValueError("Missing or ambiguous validated UFIP reference")
    return rows[0].split()[0]

def snapshot(root: Path, sha: str, folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    git(root, "fetch", "--no-tags", "origin", sha)
    for name in FILES:
        (folder / name).write_bytes(git(root, "show", f"{sha}:{name}"))
    return verify(folder)

def publish(root: Path, folder: Path, parent: str, run: str) -> str:
    meta = verify(folder)
    if meta["previous_commit"] != parent or head(root) != parent:
        raise ValueError("Reference parent changed; retry with latest validated snapshot")
    entries = []
    for name in FILES:
        blob = git(root, "hash-object", "-w", "--stdin", data=(folder/name).read_bytes()).decode().strip()
        entries.append(f"100644 blob {blob}\t{name}\n")
    tree = git(root, "mktree", data="".join(entries).encode()).decode().strip()
    commit = git(root, "-c", "user.name=github-actions[bot]", "-c",
                 "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                 "commit-tree", tree, "-p", parent, "-m", f"Validated UFIP reference: run {run}").decode().strip()
    git(root, "push", "origin", f"{commit}:{REF}")
    if head(root) != commit:
        raise ValueError("Published reference is no longer the expected commit")
    return commit

def export(folder: Path, out: Path, commit: str, now: datetime) -> dict:
    meta = verify(folder)
    start, end = default_start(now.date()), now.date()
    frame = read_observed(folder)
    if frame.date.max() > end:
        raise ValueError("Reference contains observations after production date")
    frame = frame[frame.date >= start].copy()
    out.mkdir(parents=True, exist_ok=True)
    frame.to_csv(out/OBS, index=False)
    expand_daily(frame, start, end).to_csv(out/DAILY, index=False)
    validate_csvs(out, now)
    receipt = {"reference_commit": commit, "source": meta["source"],
               "reference_observed_sha256": meta["rotterdam"]["observed_sha256"],
               "observation_count": len(frame), "last_observed": meta["last_observed"],
               "production_calendar_through": end.isoformat(),
               "sha256": {name: digest(out/name) for name in (OBS, DAILY)}}
    (out/"ufip-reference-receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print("C1 reference export:", json.dumps(receipt))
    return receipt

def execute(mode: str, root: Path, out: Path, run: str | None = None) -> dict:
    if mode not in {"collect", "export"}:
        raise ValueError("Unknown reference operation")
    with tempfile.TemporaryDirectory(prefix="c1-ufip-reference-") as work:
        prior = Path(work)/"previous"
        candidate = Path(work)/"candidate"
        accepted = Path(work)/"accepted"
        parent = head(root)
        snapshot(root, parent, prior)
        status = "reference_only"
        if mode == "collect":
            try:
                changed = prepare("live", candidate, prior, parent, run=run)
            except UfipDownloadError as exc:
                now = datetime.now(timezone.utc)
                target = now.date() - timedelta(days=1)
                last = read_observed(prior).date.max()
                if not technical_fallback_allowed(exc, last, target):
                    raise
                if head(root) != parent:
                    raise ValueError("Reference changed during fallback")
                receipt = record_status(out, export(prior, out, parent, now),
                                        "technical_fallback", str(exc))
                print(f"::warning title=UFIP technical fallback::UFIP unavailable after retries; "
                      f"validated reference {parent} through {last} reused; lag={(target-last).days} days.")
                return receipt
            if changed:
                commit = publish(root, candidate, parent, run)
                snapshot(root, commit, accepted)
                return record_status(out, export(accepted, out, commit, datetime.now(timezone.utc)),
                                     "new_observations")
            if head(root) != parent:
                raise ValueError("Reference changed during no-op collection")
            status = "no_new_observations"
        return record_status(out, export(prior, out, parent, datetime.now(timezone.utc)), status)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("collect", "export"))
    p.add_argument("--output-dir", required=True, type=Path)
    p.add_argument("--run")
    a = p.parse_args()
    if a.mode == "collect" and not a.run:
        p.error("--run required for collection")
    execute(a.mode, Path.cwd(), a.output_dir, a.run)
