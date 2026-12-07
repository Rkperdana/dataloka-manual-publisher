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

def checked(r, expected=(200,)):
    if r.status_code not in expected:
        raise RuntimeError("HTTP " + str(r.status_code))
    return r.json()

def safe_check(name, op):
    try:
        op()
        print(name + ": OK", flush=True)
        return True
    except Exception as err:
        # Exceptions, URLs and paths are never copied into public logs.
        import re
        msg = str(err)
        public = msg if re.fullmatch(r"HTTP [1-5][0-9][0-9]|MISSING|PRIVATE_ONLY|NO_ROLE|INVALID_RESPONSE", msg) else type(err).__name__
        print(name + ": FAIL " + public, flush=True)
        return False

def check_state():
    if not os.environ.get("MANUAL_STATE_TOKEN"):
        raise RuntimeError("MISSING")
    x = checked(requests.get(API, headers=headers(), timeout=15, allow_redirects=False))
    if x.get("private") is not True:
        raise RuntimeError("PRIVATE_ONLY")
    for path, field in ((BPS, "slots"), (GOLD, "dates")):
        d = checked(requests.get(API + "/contents/" + path, params={"ref": "main"},
                                 headers=headers(), timeout=20, allow_redirects=False))
        if not isinstance(json.loads(base64.b64decode(d["content"])).get(field), dict):
            raise RuntimeError("INVALID_RESPONSE")

def check_state_write():
    addr = API + "/contents/checks/access.json"
    r = requests.get(addr, params={"ref": "main"}, headers=headers(),
                     timeout=20, allow_redirects=False)
    payload = {"message": "Verify private state write access",
               "content": base64.b64encode(b'{"write_check": true}').decode(),
               "branch": "main"}
    if r.status_code != 404:
        payload["sha"] = checked(r)["sha"]
    checked(requests.put(addr, json=payload, headers=headers(), timeout=25,
                         allow_redirects=False), (200, 201))

def check_wp():
    user = os.environ.get("DATALOKA_WP_USERNAME")
    password = os.environ.get("DATALOKA_WP_APP_PASSWORD")
    if not user or not password:
        raise RuntimeError("MISSING")
    from dataloka_editorial_publisher import WPClient
    try:
        u = WPClient(user, password).call("GET", "users/me", {"context": "edit", "_fields": "id,capabilities"})
    except RuntimeError as err:
        import re
        code = re.match(r"WordPress HTTP ([1-5][0-9][0-9])\b", str(err))
        if code:
            raise RuntimeError("HTTP " + code.group(1)) from None
        raise
    if not u.get("id") or not all((u.get("capabilities") or {}).get(k) for k in (
        "edit_posts", "publish_posts", "upload_files")):
        raise RuntimeError("NO_ROLE")

def check_bps():
    from urllib.parse import quote
    key = os.environ.get("BPS_API_KEY")
    if not key:
        raise RuntimeError("MISSING")
    link = "https://webapi.bps.go.id/v1/api/list/model/th/domain/0000/var/1402/key/" + quote(key, safe="")
    j = checked(requests.get(link, params={"lang": "ind", "page": 1},
                             timeout=(8, 25), allow_redirects=False))
    if j.get("status") != "OK" or j.get("data-availability") != "available":
        raise RuntimeError("INVALID_RESPONSE")

if __name__ == "__main__":
    import sys
    mode = sys.argv[1]
    if mode == "check":
        results = [safe_check("STATE_READ", check_state), safe_check("WORDPRESS", check_wp), safe_check("BPS_API", check_bps)]
        success = all(results) and safe_check("STATE_WRITE", check_state_write)
        sys.exit(0 if success else 1)
    try:
        if mode not in ("bps", "gold"):
            raise RuntimeError("Unknown mode")
        prepare(mode)
    except Exception:
        print("Private state preparation did not pass.", file=sys.stderr)
        sys.exit(1)
