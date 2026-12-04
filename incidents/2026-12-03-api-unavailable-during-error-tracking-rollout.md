---
title: API unavailable for six minutes during error-tracking rollout
status: resolved
impact: major
components: api, worker
started: 2026-12-03T14:04:00Z
resolved: 2026-12-03T14:10:00Z
---

### Resolved 14:10 UTC
A deploy that turned on error tracking used an SDK option incompatible with the installed version, so the API process failed on start-up and the previous healthy instance was replaced. A fix making the initialisation version-agnostic and non-fatal was deployed; service returned at 14:10 UTC.

### Impact
Requests to api.deskew.dev failed for about six minutes. Queued background jobs were not lost and resumed when the worker returned. No data was affected.

### Follow-up
Error-tracking setup can no longer prevent the API from starting, and the worker now runs as a separate service so a worker restart does not affect the API.
