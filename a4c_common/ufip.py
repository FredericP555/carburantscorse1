#!/usr/bin/env python3
"""Client for the public UFIP / Énergies et Mobilités custom-value export.

The A4C Rotterdam reference is explicitly the UFIP page's Rotterdam quotation in EUR/litre,
source Thomson-Reuters, published as a 5-day moving average. The downloader validates that
public source contract before accepting an export so a future unit/method change cannot be
silently consumed under the same column name.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import sys
from datetime import date
from urllib.parse import urlsplit

import pandas as pd
import requests
from bs4 import BeautifulSoup
from openpyxl import load_workbook

UFIP_CUSTOM_URL = "https://valeurs.ufip.fr/datas/custom"
USER_AGENT = "A4C-observatoires/2.0 (+public-data research)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)
GAZOLE_HEADER_PREFIX = "GAZOLE (Rotterdam)"
ROTTERDAM_UNIT = "EUR/L"
ROTTERDAM_REFERENCE_SOURCE = "Thomson-Reuters"
ROTTERDAM_SMOOTHING = "5-day moving average"
ROTTERDAM_MIN_EUR_L = 0.05
ROTTERDAM_MAX_EUR_L = 5.0


def _format_date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def validate_ufip_source_contract(raw_html: str) -> None:
    """Require the public UFIP page to still describe the expected Rotterdam series."""
    text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
    text = " ".join(text.replace("\xa0", " ").split())
    folded = text.casefold().replace("–", "-").replace("—", "-")
    if "cotations rotterdam" not in folded:
        raise RuntimeError("UFIP source contract changed: Rotterdam quotation section not found")
    unit_ok = any(token in folded for token in ("€ /litre", "€/litre", "€ / litre", "eur/litre", "eur / litre"))
    if not unit_ok:
        raise RuntimeError("UFIP source contract changed: Rotterdam unit is no longer EUR/litre")
    if "thomson-reuters" not in folded and "thomson reuters" not in folded:
        raise RuntimeError("UFIP source contract changed: Thomson-Reuters source label not found")
    if not re.search(r"moyennes?\s+mobiles?\s+sur\s+5\s+jours", folded):
        raise RuntimeError("UFIP source contract changed: 5-day moving-average label not found")



def _diagnostic_url(url: str | None) -> str | None:
    """Expose only known public UFIP routes, never credentials, queries or arbitrary paths."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or parts.hostname != "valeurs.ufip.fr":
        return "[other origin]"
    if parts.path in ("/datas/custom", "/datas/tab"):
        path = parts.path
    elif parts.path.startswith("/cdn-cgi/"):
        path = "/cdn-cgi/[redacted]"
    else:
        path = "/[other path]"
    return f"{parts.scheme}://valeurs.ufip.fr{path}"


def _log_ufip_http_response(response, stage: str) -> None:
    """Emit bounded metadata and fixed indicators, not HTML, cookies, tokens or headers.

    Diagnostic failures must not change the existing request, validation or retry behavior.
    A positive challenge indicator is evidence, not permission to accept a response.
    """
    try:
        headers = getattr(response, "headers", {})
        mime = headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        known_mimes = {
            "text/html", "application/xhtml+xml", "text/plain", "application/json",
            "application/octet-stream", "application/zip", "application/vnd.ms-excel",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
        raw = getattr(response, "content", None)
        is_zip = isinstance(raw, bytes) and raw.startswith(b"PK")
        history = getattr(response, "history", ())
        elapsed = getattr(response, "elapsed", None)
        record = {
            "stage": stage,
            "http_status": getattr(response, "status_code", None),
            "final_url": _diagnostic_url(getattr(response, "url", None)),
            "redirect_count": len(history),
            "redirects": [
                {"status": item.status_code, "url": _diagnostic_url(item.url)}
                for item in history[:10]
            ],
            "content_type": mime if mime in known_mimes else ("other" if mime else None),
            "body_bytes": len(raw) if isinstance(raw, bytes) else None,
            "body_sha256": hashlib.sha256(raw).hexdigest() if isinstance(raw, bytes) else None,
            "elapsed_ms": round(elapsed.total_seconds() * 1000) if elapsed is not None else None,
            "zip_signature": is_zip,
            "cloudflare_server": headers.get("Server", "").strip().lower() == "cloudflare",
            "cf_ray_present": bool(headers.get("CF-Ray")),
            "cf_mitigated_challenge": headers.get("CF-Mitigated", "").strip().lower() == "challenge",
        }
        # The form is HTML. A refused export can also be HTML with status 200.
        if not is_zip and (stage.startswith("form_") or mime in (
            "text/html", "application/xhtml+xml", "text/plain", "application/json"
        ) or (isinstance(raw, bytes) and raw.lstrip().startswith(b"<"))):
            html = response.text
            soup = BeautifulSoup(html, "html.parser")
            folded = " ".join(soup.get_text(" ", strip=True).replace("\xa0", " ").split())
            folded = folded.casefold().replace("–", "-").replace("—", "-")
            title = soup.title.get_text(" ", strip=True).casefold() if soup.title else ""
            html_folded = html.casefold()
            challenge_text = any(phrase in folded for phrase in (
                "just a moment", "one moment, please",
                "please wait while your request is being verified",
                "checking your browser", "verify you are human",
                "enable javascript and cookies to continue",
                "vérification de votre navigateur", "vérifiez que vous êtes humain",
            ))
            challenge_title = any(phrase in title for phrase in (
                "just a moment", "one moment, please", "attention required",
                "verify you are human",
            ))
            token = soup.select_one('input[name="ufp_token"]')
            record["html"] = {
                "title_kind": (
                    "ufip_custom_form" if "ufip" in title and "période personnalisée" in title
                    else "challenge" if challenge_title
                    else "other" if title else "absent"
                ),
                "rotterdam_label": "cotations rotterdam" in folded,
                "eur_per_litre_label": any(label in folded for label in (
                    "€ /litre", "€/litre", "€ / litre", "eur/litre", "eur / litre"
                )),
                "thomson_reuters_label": "thomson-reuters" in folded or "thomson reuters" in folded,
                "five_day_average_label": bool(re.search(r"moyennes?\s+mobiles?\s+sur\s+5\s+jours", folded)),
                "token_field_present": token is not None,
                "token_value_present": token is not None and bool(token.get("value")),
                "gazole_field_present": soup.select_one('input[name="cotations[gazole]"]') is not None,
                "challenge_text": challenge_text,
                "cloudflare_challenge_markup": "/cdn-cgi/challenge-platform/" in html_folded or "cf-chl-" in html_folded,
                "access_denied_text": any(phrase in folded for phrase in (
                    "access denied", "request blocked", "forbidden", "accès refusé",
                )),
            }
        print("UFIP_HTTP_DIAGNOSTIC " + json.dumps(record, sort_keys=True), file=sys.stderr, flush=True)
    except Exception:
        # In particular, never dump an exception containing a raw URL or response.
        print("UFIP_HTTP_DIAGNOSTIC unavailable", file=sys.stderr, flush=True)


def _fetch_validated_contract_page(session, *, timeout: int = 90):
    """Fetch the documented UFIP form and retry once if a minimal edge-page variant is served.

    GitHub-hosted runners can receive a stripped/minimal first response from the UFIP front
    door. We still fail closed on semantics: the retry must explicitly contain the Rotterdam
    EUR/litre, Thomson-Reuters and 5-day moving-average wording before any export is accepted.
    """
    first = session.get(UFIP_CUSTOM_URL, timeout=timeout)
    _log_ufip_http_response(first, "form_initial")
    first.raise_for_status()
    try:
        validate_ufip_source_contract(first.text)
        return first
    except RuntimeError as first_error:
        retry = session.get(
            UFIP_CUSTOM_URL,
            timeout=timeout,
            headers={
                "User-Agent": BROWSER_USER_AGENT,
                "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            },
        )
        _log_ufip_http_response(retry, "form_browser_header_retry")
        retry.raise_for_status()
        try:
            validate_ufip_source_contract(retry.text)
        except RuntimeError as retry_error:
            raise RuntimeError(
                "UFIP source contract unavailable after browser-header retry; "
                f"first={first_error}; retry={retry_error}"
            ) from retry_error
        return retry


def _validated_rotterdam_value(raw_value, *, context: str) -> float:
    try:
        value = float(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid Rotterdam EUR/L value in {context}: {raw_value!r}") from exc
    if not math.isfinite(value) or not ROTTERDAM_MIN_EUR_L <= value <= ROTTERDAM_MAX_EUR_L:
        raise ValueError(f"Implausible Rotterdam EUR/L value in {context}: {raw_value!r}")
    return value


def parse_rotterdam_gazole_xlsx(raw: bytes) -> pd.DataFrame:
    """Parse the two-column UFIP export into date/value rows."""
    if not raw.startswith(b"PK"):
        raise ValueError("UFIP response is not an XLSX ZIP container")
    wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    if not wb.worksheets:
        raise ValueError("UFIP workbook has no worksheet")
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("UFIP workbook is empty")
    header = [str(v).strip() if v is not None else "" for v in rows[0]]
    try:
        date_col = header.index("Date")
    except ValueError as exc:
        raise ValueError(f"UFIP workbook has no Date column: {header}") from exc
    fuel_col = next((i for i, value in enumerate(header) if value.startswith(GAZOLE_HEADER_PREFIX)), None)
    if fuel_col is None:
        raise ValueError(f"UFIP workbook has no Rotterdam Gazole column: {header}")

    parsed = []
    for row_number, row in enumerate(rows[1:], start=2):
        if date_col >= len(row) or fuel_col >= len(row):
            continue
        raw_date, raw_value = row[date_col], row[fuel_col]
        if raw_date is None or raw_value is None:
            continue
        if hasattr(raw_date, "date"):
            d = raw_date.date()
        elif isinstance(raw_date, date):
            d = raw_date
        else:
            d = pd.to_datetime(raw_date, dayfirst=True).date()
        value = _validated_rotterdam_value(raw_value, context=f"XLSX row {row_number} ({d})")
        parsed.append((d, value))
    df = pd.DataFrame(parsed, columns=["date", "rotterdam_eur_l"])
    if not df.empty:
        df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    return df


def fetch_rotterdam_gazole(
    start_date: date,
    end_date: date,
    *,
    session: requests.Session | None = None,
    timeout: int = 90,
) -> pd.DataFrame:
    """Download the validated UFIP Rotterdam Gazole series for a custom period."""
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date")
    own_session = session is None
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", USER_AGENT)
    try:
        first = _fetch_validated_contract_page(s, timeout=timeout)
        soup = BeautifulSoup(first.text, "html.parser")
        token = soup.select_one('input[name="ufp_token"]')
        if token is None or not token.get("value"):
            raise RuntimeError("UFIP ufp_token not found in validated custom export form")
        payload = {
            "ufp_token": token["value"],
            "day_from": _format_date(start_date),
            "day_to": _format_date(end_date),
            "cotations[gazole]": "on",
        }
        response = s.post(UFIP_CUSTOM_URL, data=payload, timeout=timeout, allow_redirects=True)
        _log_ufip_http_response(response, "export_post")
        response.raise_for_status()
        frame = parse_rotterdam_gazole_xlsx(response.content)
        if not frame.empty:
            outside = frame[(frame["date"] < start_date) | (frame["date"] > end_date)]
            if not outside.empty:
                raise RuntimeError("UFIP export returned Rotterdam dates outside the requested interval")
        return frame
    finally:
        if own_session:
            s.close()


def expand_daily(observations: pd.DataFrame, start_date: date, end_date: date) -> pd.DataFrame:
    """Forward-fill weekends/holidays from the last UFIP observation."""
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date")
    calendar = pd.DataFrame({"date": pd.date_range(start_date, end_date, freq="D").date})
    source = observations.copy()
    if not source.empty:
        source["date"] = pd.to_datetime(source["date"]).dt.date
        source = source.sort_values("date").drop_duplicates("date", keep="last")
        source["rotterdam_observed"] = True
    merged = calendar.merge(source, on="date", how="left")
    if "rotterdam_observed" not in merged.columns:
        merged["rotterdam_observed"] = False
    else:
        merged["rotterdam_observed"] = merged["rotterdam_observed"].eq(True)
    merged["rotterdam_eur_l"] = pd.to_numeric(merged.get("rotterdam_eur_l"), errors="coerce").ffill()
    merged["rotterdam_carried"] = merged["rotterdam_eur_l"].notna() & ~merged["rotterdam_observed"]
    return merged
