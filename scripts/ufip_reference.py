#!/usr/bin/env python3
"""Independent UFIP reference. Phase 3: no production consumer is changed."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

import pandas as pd

from a4c_common.ufip import expand_daily, ROTTERDAM_MIN_EUR_L, ROTTERDAM_MAX_EUR_L
from scripts.fetch_ufip import CALIBRATION_HISTORY_START, fetch_rotterdam_with_retries
from scripts.rotterdam_corse_shared_v2 import shared_metadata

START = date(2026, 1, 1)
ANCHORS = {"2026-04-03", "2026-04-06", "2026-04-07", "2026-05-20",
           "2026-05-21", "2026-05-22", "2026-05-29", "2026-06-01", "2026-06-02"}
OBS = "rotterdam_gazole_observed.csv"
DAILY = "rotterdam_gazole_daily.csv"
MANIFEST = "ufip-reference.json"
SCHEMA = "a4c-ufip-reference-v1"
BRANCH = "ufip-reference-v1"
COLS = ["date", "rotterdam_eur_l"]


def select_release_tag(releases: list[dict]) -> str:
    """Select the latest published production release, not a draft or prerelease."""
    candidates = []
    for item in releases:
        tag = item.get("tagName")
        if not isinstance(tag, str) or not re.fullmatch(r"a4c-v2-shared-\d{8}T\d{6}Z-[1-9]\d*", tag):
            continue
        if item.get("isDraft") is not False or item.get("isPrerelease") is not False:
            continue
        published = item.get("publishedAt")
        if not isinstance(published, str) or not published:
            continue
        try:
            stamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is None:
            continue
        candidates.append((stamp, tag))
    if not candidates:
        raise ValueError("No published production C1 release found")
    return max(candidates)[1]


def read_observed(folder: Path, start: date = START) -> pd.DataFrame:
    raw = pd.read_csv(folder / OBS, dtype={"date": str})
    if list(raw.columns) != COLS or raw.empty:
        raise ValueError("Invalid observed schema")
    dates = pd.to_datetime(raw.date, format="%Y-%m-%d", errors="raise")
    if dates.isna().any() or dates.duplicated().any() or not dates.is_monotonic_increasing:
        raise ValueError("Invalid or duplicate observation dates")
    if raw.date.tolist() != dates.dt.strftime("%Y-%m-%d").tolist():
        raise ValueError("Noncanonical observation dates")
    if dates.iloc[0].date() != start or not ANCHORS.issubset(set(raw.date)):
        raise ValueError("Incomplete 2026 calibration history")
    values = pd.to_numeric(raw.rotterdam_eur_l, errors="raise")
    if not values.between(ROTTERDAM_MIN_EUR_L, ROTTERDAM_MAX_EUR_L).all():
        raise ValueError("Invalid observation values")
    raw["date"] = dates.dt.date
    raw["rotterdam_eur_l"] = values
    return raw


def validate_series(folder: Path, start: date = START) -> tuple[pd.DataFrame, date]:
    observed = read_observed(folder, start)
    daily = pd.read_csv(folder / DAILY, dtype={"date": str})
    if list(daily.columns) != COLS + ["rotterdam_observed", "rotterdam_carried"] or daily.empty:
        raise ValueError("Invalid daily schema")
    end = date.fromisoformat(daily.date.iloc[-1])
    if not observed.date.max() <= end <= datetime.now(timezone.utc).date():
        raise ValueError("Invalid calendar end")
    for flag in ("rotterdam_observed", "rotterdam_carried"):
        if not pd.api.types.is_bool_dtype(daily[flag]) or daily[flag].isna().any():
            raise ValueError("Invalid daily observation flags")
    expected = expand_daily(observed, start, end)
    expected["date"] = expected.date.astype(str)
    pd.testing.assert_frame_equal(daily, expected, check_dtype=False, rtol=1e-12, atol=1e-12)
    return observed, end


def series_identity(folder: Path) -> dict:
    frame, end = validate_series(folder)
    return {"first_observed": frame.date.iloc[0].isoformat(),
            "last_observed": frame.date.iloc[-1].isoformat(),
            "observation_count": len(frame), "calendar_through": end.isoformat(),
            "rotterdam": shared_metadata(folder / OBS, folder / DAILY)}


def verify(folder: Path) -> dict:
    meta = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    if meta.get("schema") != SCHEMA or meta.get("branch") != BRANCH:
        raise ValueError("Wrong reference schema")
    for key, value in series_identity(folder).items():
        if meta.get(key) != value:
            raise ValueError(f"Reference integrity mismatch: {key}")
    parent = meta.get("previous_commit")
    if parent is not None and not re.fullmatch(r"[0-9a-f]{40}", parent):
        raise ValueError("Invalid reference parent")
    source = meta.get("source")
    if not isinstance(source, dict) or source.get("kind") not in {"c1-release", "ufip-live"}:
        raise ValueError("Invalid reference provenance")
    if source["kind"] == "c1-release" and not str(source.get("tag", "")).startswith("a4c-v2-shared-"):
        raise ValueError("Invalid source release tag")
    if source["kind"] == "ufip-live" and not re.fullmatch(r"\d+/\d+", str(source.get("run", ""))):
        raise ValueError("Invalid source run")
    return meta


def compare_history(old: pd.DataFrame, new: pd.DataFrame) -> int:
    previous = old.set_index("date").rotterdam_eur_l
    candidate = new.set_index("date").rotterdam_eur_l
    if not previous.index.isin(candidate.index).all():
        raise ValueError("New source lost historical observations")
    if not previous.eq(candidate.loc[previous.index]).all():
        raise ValueError("Historical UFIP values changed; explicit revision audit required")
    # New observations in a previously missing date are permitted, not revisions.
    return len(candidate) - len(previous)


def seed(source_dir: Path, tag: str, out: Path, previous: Path | None = None) -> None:
    if not tag.startswith("a4c-v2-shared-"):
        raise ValueError("Wrong bootstrap release namespace")
    calendar = pd.read_csv(source_dir / DAILY, usecols=["date"], dtype={"date": str})
    if calendar.empty:
        raise ValueError("Empty C1 release calendar")
    start = date.fromisoformat(calendar.date.iloc[0])
    if start not in {START, CALIBRATION_HISTORY_START}:
        raise ValueError("Unexpected C1 release history window")
    frame, end = validate_series(source_dir, start)
    if start != START and (previous is None or end.year < 2027):
        raise ValueError("Shortened C1 window requires an existing full reference and a later year")
    supplied = json.loads((source_dir / "official_13_20.meta.json").read_text(encoding="utf-8"))["rotterdam"]
    computed = shared_metadata(source_dir / OBS, source_dir / DAILY)
    for key in ("provider", "reference_source", "unit", "smoothing", "series",
                "value_column", "single_download", "download_owner", "observed_asset",
                "daily_asset", "observed_sha256", "daily_sha256", "corsica_calibration"):
        if supplied.get(key) != computed[key]:
            raise ValueError(f"C1 release contract or digest mismatch: {key}")
    if start == START:
        for name in (OBS, DAILY):
            shutil.copyfile(source_dir / name, out / name)
    else:
        old = read_observed(previous)
        # From 2027 C1's shared export starts on 2026-04-01. Preserve all earlier
        # accepted observations and check all overlapping dates and values.
        compare_history(old[old.date >= start], frame)
        merged = pd.concat([old[old.date < start], frame], ignore_index=True)
        merged.to_csv(out / OBS, index=False)
        expand_daily(merged, START, end).to_csv(out / DAILY, index=False)


def prepare(mode: str, out: Path, previous: Path | None, parent: str | None,
            source_dir: Path | None = None, tag: str | None = None, run: str | None = None) -> bool:
    if (previous is None) != (parent is None):
        raise ValueError("Reference parent and previous snapshot must be paired")
    if previous is not None:
        verify(previous)
    out.mkdir(parents=True, exist_ok=True)
    if mode == "seed":
        if source_dir is None or tag is None:
            raise ValueError("Missing C1 release input")
        seed(source_dir, tag, out, previous)
        provenance = {"kind": "c1-release", "tag": tag}
    elif mode == "live":
        if previous is None:
            raise ValueError("Bootstrap from a validated C1 release before live collection")
        if not re.fullmatch(r"\d+/\d+", run or ""):
            raise ValueError("Missing live collection run identity")
        end = datetime.now(timezone.utc).date()
        frame = fetch_rotterdam_with_retries(START, end, attempts=4, delay_seconds=30)
        frame.to_csv(out / OBS, index=False)
        expand_daily(frame, START, end).to_csv(out / DAILY, index=False)
        provenance = {"kind": "ufip-live", "run": run}
    else:
        raise ValueError("Invalid collection mode")
    info = series_identity(out)
    if previous is not None:
        old = read_observed(previous)
        new = read_observed(out)
        additions = compare_history(old, new)
        if additions == 0:
            print("No new observations; leave the validated reference untouched")
            return False
    else:
        additions = info["observation_count"]
    meta = {"schema": SCHEMA, "branch": BRANCH, "previous_commit": parent,
            "source": provenance, **info}
    (out / MANIFEST).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    verify(out)
    print(f"UFIP reference validated: {info['observation_count']} observations, through {info['last_observed']}; additions={additions}")
    return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("seed", "live", "verify"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--parent")
    p.add_argument("--source-dir", type=Path)
    p.add_argument("--tag")
    p.add_argument("--run")
    p.add_argument("--decision", type=Path)
    a = p.parse_args()
    if a.mode == "verify":
        meta = verify(a.out)
        print(f"Reference verified: {meta['observation_count']} observations through {meta['last_observed']}")
    else:
        if a.decision is None:
            p.error("--decision required")
        changed = prepare(a.mode, a.out, a.previous, a.parent, a.source_dir, a.tag, a.run)
        a.decision.write_text("true\n" if changed else "false\n")


if __name__ == "__main__":
    main()
