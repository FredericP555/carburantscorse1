#!/usr/bin/env python3
"""Seal and verify a single, already source-validated UFIP download.

No network request is performed here. The original source-contract validation remains in
fetch_ufip.py. A retry snapshot is bound to the exact run, attempt and prior shared release;
a stale, corrupt or inconsistent snapshot fails closed, never falling back to another fetch.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from a4c_common.ufip import (
    ROTTERDAM_MIN_EUR_L, ROTTERDAM_MAX_EUR_L, ROTTERDAM_UNIT,
    ROTTERDAM_REFERENCE_SOURCE, ROTTERDAM_SMOOTHING, expand_daily,
)
from scripts.fetch_ufip import default_start

OBSERVED = "rotterdam_gazole_observed.csv"
DAILY = "rotterdam_gazole_daily.csv"
MANIFEST = "ufip-handoff.json"
SCHEMA = "a4c-ufip-handoff-v1"
CONTRACT = {
    "unit": ROTTERDAM_UNIT,
    "reference_source": ROTTERDAM_REFERENCE_SOURCE,
    "smoothing": ROTTERDAM_SMOOTHING,
}


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def validate_csvs(directory: Path, now: datetime) -> None:
    end = now.date()
    start = default_start(end)
    observed = pd.read_csv(directory / OBSERVED)
    if list(observed.columns) != ["date", "rotterdam_eur_l"] or observed.empty:
        raise ValueError("Invalid observed UFIP schema or empty source")
    dates = pd.to_datetime(observed["date"], format="%Y-%m-%d", errors="raise")
    if dates.isna().any() or dates.duplicated().any() or not dates.is_monotonic_increasing:
        raise ValueError("Invalid, duplicate or unsorted observation dates")
    if not dates.dt.date.between(start, end).all():
        raise ValueError("UFIP observations outside the production window")
    values = pd.to_numeric(observed["rotterdam_eur_l"], errors="raise")
    if not values.between(ROTTERDAM_MIN_EUR_L, ROTTERDAM_MAX_EUR_L).all():
        raise ValueError("Invalid UFIP values")
    observed["date"] = dates.dt.date
    observed["rotterdam_eur_l"] = values
    expected = expand_daily(observed, start, end)
    expected["date"] = expected["date"].astype(str)
    actual = pd.read_csv(directory / DAILY)
    # Recompute the calendar and all observed/carried flags without calling the source.
    pd.testing.assert_frame_equal(actual, expected, check_dtype=False, rtol=1e-12, atol=1e-12)


def identity(baseline_tag: str, run_id: str, attempt: str) -> dict:
    if not baseline_tag.startswith("a4c-v2-shared-") or not run_id.isdecimal() or not attempt.isdecimal():
        raise ValueError("Invalid UFIP handoff identity")
    return {"schema": SCHEMA, "baseline_tag": baseline_tag, "run_id": run_id,
            "attempt": attempt, "contract": CONTRACT}


def seal(directory: Path, baseline_tag: str, run_id: str, attempt: str, now: datetime) -> None:
    validate_csvs(directory, now)
    payload = identity(baseline_tag, run_id, attempt)
    payload["created_at"] = now.isoformat()
    payload["sha256"] = {name: digest(directory / name) for name in (OBSERVED, DAILY)}
    (directory / MANIFEST).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def verify(directory: Path, baseline_tag: str, run_id: str, attempt: str, now: datetime) -> None:
    payload = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    for key, value in identity(baseline_tag, run_id, attempt).items():
        if payload.get(key) != value:
            raise ValueError(f"UFIP handoff identity mismatch: {key}")
    created = datetime.fromisoformat(payload["created_at"])
    if created.tzinfo is None or not timedelta(0) <= now - created <= timedelta(hours=12):
        raise ValueError("Expired or future-dated UFIP handoff")
    if created.astimezone(timezone.utc).date() != now.date():
        raise ValueError("UFIP handoff belongs to another production day")
    expected = {name: digest(directory / name) for name in (OBSERVED, DAILY)}
    if payload.get("sha256") != expected:
        raise ValueError("UFIP handoff SHA-256 mismatch")
    validate_csvs(directory, now)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("seal", "verify"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--baseline-tag", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--attempt", required=True)
    args = parser.parse_args()
    action = seal if args.mode == "seal" else verify
    action(args.directory, args.baseline_tag, args.run_id, args.attempt, datetime.now(timezone.utc))
    print(f"UFIP handoff {args.mode}: OK (run {args.run_id}, attempt {args.attempt})")


if __name__ == "__main__":
    main()
