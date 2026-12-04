# Deskew status page

Public status page for the Deskew API, dashboard and docs, served by GitHub Pages at
**https://status.deskew.dev** from this repository. No server: a GitHub Actions probe checks the
production hosts every 10 minutes and commits data files; `index.html` renders them in the browser.

```
index.html                 the page (fetches data/*.json; no build step)
scripts/probe.py           the probe; stdlib Python, also runs on a laptop with --dry-run
data/status.json           current state per component, overall state, last check
data/events.json           state transitions; the 90-day uptime bars are computed from these
data/incidents.json        rendered incidents (manual + automatic), newest first
data/auto_incidents.json   incidents the probe opened and closed on its own
incidents/*.md             incidents written by a person (see below)
.github/workflows/probe.yml
CNAME                      status.deskew.dev
```

Components: **API** (`/health` ok), **Processing** (`/health` reports a live worker heartbeat),
**Dashboard**, **Documentation**. A component is `operational`, `degraded` (correct answer but
slower than 8 s) or `down` (wrong status, wrong body or no answer after 3 attempts).

## Writing an incident

Create `incidents/YYYY-MM-DD-short-slug.md`:

```markdown
---
title: Slow OCR for scanned pages
status: monitoring          # investigating | identified | monitoring | resolved
impact: minor               # minor | major
components: api, worker     # ids: api, worker, dashboard, docs
started: 2026-12-10T09:15:00Z
resolved:                   # fill in when done
---

### Identified 09:40 UTC
Text of the update, newest first.

### Investigating 09:15 UTC
First update.
```

Commit to `main`; the probe workflow runs on pushes to `incidents/` and re-renders the page within a
minute. The probe also opens an automatic incident when a component goes down and closes it when it
recovers; edit `data/auto_incidents.json` only to add a post-mortem line, or write a proper incident
file and leave the automatic one as the detection record.

## Alerts

While anything is down the workflow keeps one issue labelled `probe` open in this repository and
comments on each failing run; it closes the issue on recovery. Watch the repository (or subscribe to
issues) to get notified. The old probe in the backend repository was removed when this page went live.

## Setup (done once)

1. Repository `ekansh-metricall/deskew-status`, public (GitHub Pages is free only for public repos).
2. Settings → Pages → Source: *Deploy from a branch*, branch `main`, folder `/ (root)`.
3. DNS: `CNAME status.deskew.dev → ekansh-metricall.github.io` at the DNS provider, then in
   Settings → Pages set the custom domain to `status.deskew.dev` and tick *Enforce HTTPS* once the
   certificate is issued (a few minutes).
4. Run the `probe` workflow once by hand to create the first data files.

Local check without writing anything:

```bash
python3 scripts/probe.py --dry-run
```
