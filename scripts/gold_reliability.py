"""State and recovery helpers for the Dataloka daily gold publisher."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, time
import hashlib
import json
import re
import urllib.error
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Jakarta")
TERMINAL = {"PUBLISHED", "ALREADY_PUBLISHED", "LEDGER_RECONCILED", "EDITORIAL_PROTECTED"}


def fingerprint(snapshot: dict) -> str:
    canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def deterministic_identity(day: date) -> tuple[str, str]:
    months = ("januari", "februari", "maret", "april", "mei", "juni",
              "juli", "agustus", "september", "oktober", "november", "desember")
    request_id = "emas-pegadaian-" + day.strftime("%Y%m%d")
    slug = f"harga-emas-pegadaian-hari-ini-{day.day}-{months[day.month - 1]}-{day.year}"
    return request_id, slug


def is_terminal(status: str | None) -> bool:
    return status in TERMINAL


def should_skip_remote(history: dict, day: date) -> bool:
    key = day.isoformat()
    return (key in history.get("published_dates", []) or
            is_terminal((history.get("publication_ledger", {}).get(key) or {}).get("status")))


def needs_recovery(now: datetime, published: bool, primary_running: bool) -> bool:
    local = now.astimezone(TZ)
    if published or primary_running:
        return False
    return time(9, 0) <= local.time().replace(tzinfo=None) <= time(17, 0)


def reconcile_post(post: dict | None, request_id: str) -> str | None:
    """Return a safe state from a same-slug WordPress lookup; never edits a post."""
    if post is None:
        return None
    status = post.get("status")
    raw = (post.get("content") or {}).get("raw", "")
    marker_prefix = f"<!-- dataloka-editorial:{request_id}:"
    if status == "publish":
        return "LEDGER_RECONCILED" if marker_prefix in raw else "EDITORIAL_PROTECTED"
    if status == "draft" and marker_prefix in raw:
        return "PUBLISHING"
    return "EDITORIAL_PROTECTED"


def classify_failure(exc: Exception) -> str:
    if type(exc).__name__ == "SourceDateNotReady":
        return "SOURCE_NOT_READY"
    message = str(exc).lower()
    code_match = re.search(r"(?:http\s*)?(401|403|429|502|503|504|522)", message)
    if "wordpress" in message and any(x in message for x in ("timeout", "unavailable", "retry-after")):
        return "WORDPRESS_TEMPORARY_ERROR"
    if code_match:
        code = int(code_match.group(1))
        if code in (401, 403) and "wordpress" in message:
            return "AUTH_ERROR"
        if code in (429, 502, 503, 504, 522):
            return "WORDPRESS_TEMPORARY_ERROR" if "wordpress" in message else "SOURCE_UNAVAILABLE"
        return "SOURCE_UNAVAILABLE"
    if isinstance(exc, (TimeoutError, ConnectionError, urllib.error.URLError)):
        return "SOURCE_UNAVAILABLE"
    if isinstance(exc, (ValueError, json.JSONDecodeError)):
        return "PARSE_ERROR"
    return "FAILED"


def merge_history(remote: dict, local: dict) -> dict:
    """Merge two v1 histories without dropping dates or terminal publication facts."""
    if remote.get("version") != 1 or local.get("version") != 1:
        raise ValueError("Unsupported gold history version")
    merged = deepcopy(remote)
    merged.setdefault("dates", {})
    merged.setdefault("published_dates", [])
    merged.setdefault("publication_ledger", {})
    conflicts = list(merged.get("history_conflicts", []))

    for day, prices in local.get("dates", {}).items():
        if day not in merged["dates"]:
            merged["dates"][day] = deepcopy(prices)
        elif merged["dates"][day] != prices:
            item = {"date": day, "remote": deepcopy(merged["dates"][day]),
                    "local": deepcopy(prices), "resolution": "kept_remote"}
            if item not in conflicts:
                conflicts.append(item)

    merged["published_dates"] = sorted(set(merged["published_dates"]) |
                                       set(local.get("published_dates", [])))
    remote_ledger = merged["publication_ledger"]
    for day, candidate in local.get("publication_ledger", {}).items():
        current = remote_ledger.get(day)
        if current is None:
            remote_ledger[day] = deepcopy(candidate)
            continue
        a, b = current, candidate
        terminal_a, terminal_b = is_terminal(a.get("status")), is_terminal(b.get("status"))
        if terminal_a and not terminal_b:
            chosen, other = a, b
        elif terminal_b and not terminal_a:
            chosen, other = b, a
        else:
            ta = a.get("verified_at") or a.get("last_checked_at") or ""
            tb = b.get("verified_at") or b.get("last_checked_at") or ""
            chosen, other = (b, a) if tb > ta else (a, b)
        record = deepcopy(other)
        record.update(deepcopy(chosen))
        record["attempt_count"] = max(int(a.get("attempt_count", 0)),
                                      int(b.get("attempt_count", 0)))
        for field in ("last_checked_at", "verified_at"):
            values = [x.get(field) for x in (a, b) if x.get(field)]
            if values:
                record[field] = max(values)
        remote_ledger[day] = record
    merged["history_conflicts"] = conflicts
    # Keep unknown compatible v1 fields from both histories without dropping remote data.
    for key, value in local.items():
        if key not in merged:
            merged[key] = deepcopy(value)
    return merged
