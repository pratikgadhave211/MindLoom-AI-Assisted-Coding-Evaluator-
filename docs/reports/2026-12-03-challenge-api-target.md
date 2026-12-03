# Challenge API latency target — 3 December 2026

## Result

Both endpoints met the proposed **p95 under 500 ms for successful requests** during this short, warm-cache, local test.

| Endpoint | Successful samples | p50 | p95 | Maximum | Errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| `GET /challenges` | 72 | 61.61 ms | 93.74 ms | 1,761.34 ms | 0 |
| `GET /challenges/flaskr-secure-search` | 72 | 58.16 ms | 78.94 ms | 81.03 ms | 0 |

The maximum list request exceeded 500 ms even though its p95 met the target. The p95 target does not mean every request must finish under 500 ms. p95 values are calculated separately for successful measured requests for each endpoint.

## Test conditions

- Five active virtual users for 30 seconds, with two seconds of wait time between iterations.
- Each iteration requested the challenge list and then the individual challenge.
- Both Redis entries were warmed before measuring; setup used two additional successful requests.
- Requests went through a separate local Kong gateway, token-bucket plugin, session-auth plugin, FastAPI, the existing challenge-cache Redis and PostgreSQL session checks.
- A single temporary account/session was shared by the virtual users. The test-only gateway used a high rate limit to avoid testing the IP bucket; the normal gateway configuration was not changed.
- k6 ran in Docker with a two-CPU and 1 GiB limit. k6, gateway, FastAPI, PostgreSQL and Redis shared one computer.
- The reported duration is k6 request duration: send + waiting + receive; it excludes initial connection setup and browser rendering.
- No workspaces, submissions, AI model calls, or Grafana dashboard were used.

These 72 samples per endpoint demonstrate that the target was met under these conditions only. They do not demonstrate the target at 1,000 or more users; the earlier 1,000-user ramp stopped with a high error rate.

## Reproduction

The test script is `load-tests/challenge_targets.js`, and the test-only gateway/account orchestration is `load-tests/run_local.py --targets`. Results are stored in the ignored `.runtime/load-tests/` directory. The temporary test backend, gateway, Redis, and account were cleaned up after the run.
