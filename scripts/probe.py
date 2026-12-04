#!/usr/bin/env python3
"""Probe the production endpoints and maintain the status site's data files.

Standard library only; runs in GitHub Actions every 10 minutes and from a laptop
(`python3 scripts/probe.py --dry-run`). It keeps:

  data/status.json     current state per component, overall state, last check time
  data/events.json     state transitions ({component, state, at}); uptime is derived from these
  data/incidents.json  incidents rendered from incidents/*.md plus automatic ones

Exit code 1 when any component is not operational, so the workflow can file an issue. The script
only rewrites files when something changed, and refreshes the heartbeat once per day, so the
repository does not accumulate a commit per check.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
INCIDENTS = ROOT / "incidents"

# name, url, expected status, max seconds, extra check (callable on body or None)
COMPONENTS = [
    {
        "id": "api",
        "name": "API",
        "description": "api.deskew.dev · /v1 extraction endpoints",
        "url": "https://api.deskew.dev/health",
        "expect": 200,
        "timeout": 15,
        "body_must_contain": '"ok":true',
    },
    {
        "id": "worker",
        "name": "Processing",
        "description": "Background workers that run jobs",
        "url": "https://api.deskew.dev/health",
        "expect": 200,
        "timeout": 15,
        "body_must_contain": '"worker_alive":true',
    },
    {
        "id": "dashboard",
        "name": "Dashboard",
        "description": "app.deskew.dev",
        "url": "https://app.deskew.dev/login",
        "expect": 200,
        "timeout": 20,
    },
    {
        "id": "docs",
        "name": "Documentation",
        "description": "docs.deskew.dev",
        "url": "https://docs.deskew.dev/",
        "expect": 200,
        "timeout": 20,
    },
]

DEGRADED_AFTER_SECONDS = 8.0  # slower than this but correct → degraded, not down
RETRIES = 2


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def fetch(url: str, timeout: int) -> tuple[int, str, float]:
    t0 = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": "deskew-status-probe/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https URLs)
            body = r.read(65536).decode("utf-8", "replace")
            return r.status, body, time.perf_counter() - t0
    except urllib.error.HTTPError as e:
        return e.code, "", time.perf_counter() - t0
    except Exception:  # noqa: BLE001 (timeouts, DNS, TLS)
        return 0, "", time.perf_counter() - t0


def check(component: dict) -> dict:
    last = (0, "", 0.0)
    for attempt in range(RETRIES + 1):
        code, body, secs = fetch(component["url"], component["timeout"])
        last = (code, body, secs)
        ok = code == component["expect"] and (
            component.get("body_must_contain", "") in body if component.get("body_must_contain") else True
        )
        if ok:
            state = "degraded" if secs > DEGRADED_AFTER_SECONDS else "operational"
            return {"state": state, "http": code, "seconds": round(secs, 2)}
        if attempt < RETRIES:
            time.sleep(5)
    code, body, secs = last
    return {"state": "down", "http": code, "seconds": round(secs, 2)}


def load(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def parse_incident(md: Path) -> dict | None:
    text = md.read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return None
    meta: dict = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    body = m.group(2).strip()
    updates = []
    for block in re.split(r"\n(?=### )", body):
        block = block.strip()
        if not block:
            continue
        head, _, rest = block.partition("\n")
        updates.append({"heading": head.lstrip("# ").strip(), "text": rest.strip()})
    return {
        "id": md.stem,
        "title": meta.get("title", md.stem),
        "status": meta.get("status", "resolved"),
        "impact": meta.get("impact", "minor"),
        "components": [c.strip() for c in meta.get("components", "").split(",") if c.strip()],
        "started": meta.get("started"),
        "resolved": meta.get("resolved") or None,
        "updates": updates,
        "automatic": False,
    }


def render_incidents(auto: list[dict]) -> list[dict]:
    items = [i for i in (parse_incident(p) for p in sorted(INCIDENTS.glob("*.md"))) if i]
    items.extend(auto)
    items.sort(key=lambda i: i.get("started") or "", reverse=True)
    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="probe and print, write nothing")
    a = ap.parse_args()

    t = now()
    status = load(DATA / "status.json", {"components": {}, "overall": "operational"})
    events: list[dict] = load(DATA / "events.json", [])
    auto_incidents: list[dict] = load(DATA / "auto_incidents.json", [])

    results = {c["id"]: check(c) for c in COMPONENTS}
    changed = False
    for c in COMPONENTS:
        cid = c["id"]
        res = results[cid]
        prev = (status["components"].get(cid) or {}).get("state")
        if res["state"] != prev:
            changed = True
            events.append({"component": cid, "state": res["state"], "at": iso(t)})
            if res["state"] == "down":
                auto_incidents.append(
                    {
                        "id": f"auto-{cid}-{t.strftime('%Y%m%dT%H%M%SZ')}",
                        "title": f"{c['name']} unavailable",
                        "status": "investigating",
                        "impact": "major" if cid in ("api", "worker") else "minor",
                        "components": [cid],
                        "started": iso(t),
                        "resolved": None,
                        "updates": [
                            {
                                "heading": f"Detected {iso(t)}",
                                "text": f"Automated probe: {c['name']} returned HTTP {res['http'] or 'no response'} after {RETRIES + 1} attempts.",
                            }
                        ],
                        "automatic": True,
                    }
                )
            elif prev == "down":
                for inc in auto_incidents:
                    if cid in inc["components"] and inc["resolved"] is None:
                        inc["resolved"] = iso(t)
                        inc["status"] = "resolved"
                        inc["updates"].append(
                            {"heading": f"Recovered {iso(t)}", "text": "Automated probe: responding normally again."}
                        )
        status["components"][cid] = {
            "name": c["name"],
            "description": c["description"],
            "state": res["state"],
            "http": res["http"],
            "seconds": res["seconds"],
        }

    states = [v["state"] for v in status["components"].values()]
    overall = "down" if "down" in states else "degraded" if "degraded" in states else "operational"
    if overall != status.get("overall"):
        changed = True
    status["overall"] = overall
    status["checked_at"] = iso(t)
    status["interval_minutes"] = 10

    # Daily heartbeat so "last checked" never looks abandoned, without a commit per probe.
    last_write = status.get("written_at")
    heartbeat_due = not last_write or datetime.fromisoformat(last_write.replace("Z", "+00:00")) < t - timedelta(hours=24)

    for cid, res in results.items():
        print(f"{cid:<10} {res['state']:<12} http={res['http']} {res['seconds']}s")
    print(f"overall    {overall}  changed={changed} heartbeat_due={heartbeat_due}")

    if a.dry_run:
        return 0 if overall == "operational" else 1

    # Prune events older than 100 days (the page shows 90) and incidents older than a year.
    cutoff = iso(t - timedelta(days=100))
    events = [e for e in events if e["at"] >= cutoff]
    year_ago = iso(t - timedelta(days=366))
    auto_incidents = [i for i in auto_incidents if (i.get("started") or "") >= year_ago or i["resolved"] is None]

    DATA.mkdir(exist_ok=True)
    incidents = render_incidents(auto_incidents)
    prev_incidents = load(DATA / "incidents.json", None)
    if changed or heartbeat_due or prev_incidents != incidents:
        status["written_at"] = iso(t)
        (DATA / "status.json").write_text(json.dumps(status, indent=2) + "\n")
        (DATA / "events.json").write_text(json.dumps(events, indent=2) + "\n")
        (DATA / "auto_incidents.json").write_text(json.dumps(auto_incidents, indent=2) + "\n")
        (DATA / "incidents.json").write_text(json.dumps(incidents, indent=2) + "\n")
        print("data files updated")
    else:
        print("no change; nothing written")
    return 0 if overall == "operational" else 1


if __name__ == "__main__":
    sys.exit(main())
