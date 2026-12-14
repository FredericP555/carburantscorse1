#!/usr/bin/env python3
"""One-off, append-only manual UFIP recovery for the week of 2026-12-07.

Use only the exact validated C1 baseline and the user-supplied UFIP export.
No historical observation can be changed, removed or filled with invented values.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from a4c_common.ufip import expand_daily
from scripts.fetch_ufip import default_start
from scripts.ufip_handoff import OBSERVED, DAILY, validate_csvs
from scripts.ufip_retry_policy import release_contract_current

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "inputs/ufip-manual/2026-12-11.csv"
PROVENANCE = INPUT.with_suffix(".json")
BASELINE_TAG = "a4c-v2-shared-20261214T061232Z-49224536804"
BASELINE_SHA = "b8e11a2bb7c809df812ccbb7e6c8b72bb97dba93f61540e1d75e4fe98cbb5866"
LAST_BASELINE = date(2026, 12, 4)
NEW_DAYS = [date(2026, 12, d) for d in range(7, 12)]
EXPECTED_VALUES = [0.869, 0.855, 0.839, 0.823, 0.814]


def load(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    if list(frame.columns) != ["date", "rotterdam_eur_l"] or frame.empty:
        raise ValueError(f"Invalid UFIP CSV: {path}")
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="raise").dt.date
    if frame["date"].isna().any() or frame["date"].duplicated().any() or not frame["date"].is_monotonic_increasing:
        raise ValueError(f"Invalid UFIP date sequence: {path}")
    frame["rotterdam_eur_l"] = pd.to_numeric(frame["rotterdam_eur_l"], errors="raise")
    return frame


def append_verified(baseline: pd.DataFrame, supplied: pd.DataFrame) -> pd.DataFrame:
    if baseline["date"].max() != LAST_BASELINE:
        raise ValueError("Unexpected baseline last observation")
    common = supplied[supplied["date"] <= LAST_BASELINE].reset_index(drop=True)
    reference = baseline[baseline["date"] >= supplied["date"].min()].reset_index(drop=True)
    if len(common) != 15 or len(reference) != 15:
        raise ValueError("Expected 15 overlapping published observations")
    pd.testing.assert_frame_equal(common, reference, check_dtype=False, check_exact=True)
    new = supplied[supplied["date"] > LAST_BASELINE].reset_index(drop=True)
    if new["date"].tolist() != NEW_DAYS or new["rotterdam_eur_l"].tolist() != EXPECTED_VALUES:
        raise ValueError("Manual observations differ from the independently recovered UFIP data")
    merged = pd.concat([baseline, new], ignore_index=True)
    pd.testing.assert_frame_equal(merged.iloc[:len(baseline)].reset_index(drop=True), baseline.reset_index(drop=True), check_exact=True)
    return merged


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--baseline-tag", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if not date(2026, 12, 14) <= now.date() <= date(2026, 12, 20):
        raise ValueError("One-off manual input expired")
    if args.baseline_tag != BASELINE_TAG:
        raise ValueError("Manual input not authorized for this baseline release")
    source = args.baseline_dir / OBSERVED
    if sha256(source.read_bytes()).hexdigest() != BASELINE_SHA:
        raise ValueError("Published baseline SHA-256 mismatch")
    meta = json.loads((args.baseline_dir / "official_13_20.meta.json").read_text())
    if not release_contract_current(meta) or meta["rotterdam"]["observed_sha256"] != BASELINE_SHA:
        raise ValueError("Published baseline does not attest the expected UFIP contract and digest")
    provenance = json.loads(PROVENANCE.read_text())
    baseline = load(source)
    supplied = load(INPUT)
    if len(supplied) != provenance["rows"] or provenance["baseline_tag"] != BASELINE_TAG:
        raise ValueError("Manual source provenance mismatch")
    merged = append_verified(baseline, supplied)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    merged.to_csv(args.output_dir / OBSERVED, index=False)
    expand_daily(merged, default_start(now.date()), now.date()).to_csv(args.output_dir / DAILY, index=False)
    validate_csvs(args.output_dir, now)
    print(f"MANUAL UFIP source: {provenance['filename']} SHA-256={provenance['sha256']}")
    print(f"Historical rows preserved: {len(baseline)}; exact overlaps: 15; new observations: 5")
    print(f"UFIP range: {merged['date'].min()} -> {merged['date'].max()}")


if __name__ == "__main__":
    main()
