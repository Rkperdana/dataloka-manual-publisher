"""Allowlisted state fetches for the dedicated private repository."""
import base64
import json
import os
from pathlib import Path
import requests

REPO = "Rkperdana/dataloka-manual-state"
GOLD = "data/gold-history.json"
BPS = "bps_evergreen/slot_ledger.json"
ROOT = Path(__file__).resolve().parents[1]
API = "https://api.github.com/repos/" + REPO
HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
GOLD_SHA = ROOT / ".private-gold-sha"
GOLD_ASSETS = [f"assets/gold/{i:02d}.jpg" for i in range(1, 8)]
BPS_ASSETS = ["bps_evergreen/assets/" + n for n in (
    "bps-generic-01-kaca-pembesar.jpg", "bps-generic-02-kalkulator.jpg",
    "bps-generic-03-analisis-laporan.jpg", "bps-generic-04-laptop.jpg",
    "bps-generic-05-monitor.jpg", "bps-generic-06-tablet.jpg", "uhh-dataloka-2026.png")]

def headers():
    return {**HEADERS, "Authorization": "Bearer " + os.environ["MANUAL_STATE_TOKEN"]}

def read(path):
    r = requests.get(API + "/contents/" + path, params={"ref": "main"},
                     headers=headers(), timeout=25, allow_redirects=False)
    if r.status_code != 200:
        raise RuntimeError("Private state could not be read")
    f = r.json()
    return base64.b64decode(f["content"]), f["sha"]

def verify_private():
    r = requests.get(API, headers=headers(), timeout=12, allow_redirects=False)
    if r.status_code != 200 or r.json().get("private") is not True:
        raise RuntimeError("Cannot verify private state repository")

def write_gold_history(doc):
    verify_private()
    data = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode()
    r = requests.put(API + "/contents/" + GOLD, headers=headers(), timeout=25,
                     allow_redirects=False, json={
                         "message": "Update gold publication state",
                         "content": base64.b64encode(data).decode(),
                         "sha": GOLD_SHA.read_text(), "branch": "main"})
    if r.status_code != 200:
        raise RuntimeError("Private state update rejected; do not retry publication")
    GOLD_SHA.write_text(r.json()["content"]["sha"])

def materialize(path):
    raw, sha = read(path)
    local = ROOT / path
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(raw)
    return sha

def prepare(mode):
    verify_private()
    if mode in ("check", "bps"):
        data, _ = read(BPS)
        if not isinstance(json.loads(data).get("slots"), dict):
            raise RuntimeError("Invalid BPS ledger")
    if mode in ("check", "gold"):
        data, _ = read(GOLD)
        if not isinstance(json.loads(data).get("dates"), dict):
            raise RuntimeError("Invalid gold history")
    if mode == "gold":
        GOLD_SHA.write_text(materialize(GOLD))
        for path in GOLD_ASSETS:
            materialize(path)
    if mode == "bps":
        materialize(BPS)
        for path in BPS_ASSETS:
            materialize(path)

def check_credentials():
    from dataloka_editorial_publisher import WPClient
    w = WPClient(os.environ.get("DATALOKA_WP_USERNAME"), os.environ.get("DATALOKA_WP_APP_PASSWORD"))
    u = w.call("GET", "users/me", {"context": "edit", "_fields": "id,capabilities"})
    if not u.get("id") or not all((u.get("capabilities") or {}).get(k) for k in (
         "edit_posts", "publish_posts", "upload_files")):
        raise RuntimeError("WordPress permissions incomplete")
    if not os.environ.get("BPS_API_KEY"):
        raise RuntimeError("BPS credential missing")
    from urllib.parse import quote
    key = quote(os.environ["BPS_API_KEY"], safe="")
    r = requests.get("https://webapi.bps.go.id/v1/api/list/model/var/domain/0000/page/1/key/" + key,
                     timeout=(8, 25), allow_redirects=False)
    if r.status_code != 200 or r.json().get("status") != "OK":
        raise RuntimeError("BPS API check did not pass")
    print("WordPress, BPS API and private ledgers verified without writing.")

if __name__ == "__main__":
    import sys
    try:
        mode = sys.argv[1]
        if mode not in ("check", "gold", "bps"):
            raise RuntimeError("Unknown mode")
        prepare(mode)
        if mode == "check":
            check_credentials()
    except Exception:
        print("Private state or credential check did not pass.", file=sys.stderr)
        sys.exit(1)
