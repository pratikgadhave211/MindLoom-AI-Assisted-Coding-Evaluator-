# MindLoom local load test — 2 December 2026

## Result

The 1,000-user target did not finish. The diagnostic run stopped automatically when its HTTP failure rate exceeded the configured 10% safety threshold. k6 observed a maximum of 836 active virtual users before the stop; active users include users waiting between requests.

The 5,000- and 10,000-user batches were not run because the first batch failed its stop condition. These results do not establish production capacity.

## What was tested

- Endpoint: authenticated `GET /agent-api/challenges`, using the real session checks and challenge cache.
- One isolated Kong container and rate-limit Redis with a high test-only request limit. The normal gateway configuration was unchanged.
- A separate FastAPI process, the existing local PostgreSQL and challenge-cache Redis, and one temporary user/session shared by the simulated users.
- Five seconds of think time after each request; no workspace creation, agent calls, submissions, or model calls.
- k6 ran in Docker with a two-CPU and 1 GiB container limit. The load generator and services shared one computer.
- k6 terminal/JSON output was used; no Grafana dashboard or system-resource telemetry was configured.

## Measured results

The corrected diagnostic run used a 20-second ramp toward 1,000 virtual users, then a planned 15-second hold and 5-second ramp-down. It stopped during the ramp after roughly 18 seconds.

- Peak observed active virtual users: **836 of 1,000 target**.
- Requests: **1,068**; approximately **60.1 requests/second** overall during the aborted run.
- Successful HTTP 200 responses: **925**; approximately **52.1/second** during the run.
- HTTP 503 responses: **143**, or **13.39%**. No HTTP 401, 429 or other response statuses were recorded in this run.
- Response time p95: **5.18 seconds**, including both successful and failed responses.
- These rates are averages over a short, aborted ramp, not sustained throughput.

An earlier run stopped at 685 observed virtual users with 750 requests, 15.6% failed and p95 3.63 seconds. It did not record individual status codes and its k6 configuration contained a warning about an unsupported option, so the corrected run above is the better diagnostic result. The small five-user smoke checks succeeded before each run, but each had only ten requests and is not a capacity measurement.

## What the result does and does not show

The test shows that the local stack returned HTTP 503s under this particular ramp. It did not record 503 response bodies or collect CPU, memory, gateway error, database-pool or load-generator telemetry. Therefore the specific cause is **not established**. k6, Kong, FastAPI, Redis and PostgreSQL were competing for resources on one machine, and the load generator itself had a CPU/memory cap.

Potential areas to measure next are gateway authentication subrequests and timeouts, repeated session database reads, PostgreSQL connection creation, FastAPI concurrency, cache-hit logging and load-generator resource use. These are hypotheses, not proven causes. Before increasing traffic, capture response source/body categories, gateway/upstream timing, connection counts and resource metrics. Repeat on a separate load generator and deployed test environment for a meaningful capacity estimate.

## Kafka assessment from code inspection

The current submission path creates a snapshot and starts an in-process daemon thread (`coding-agent/src/coding_agent/attempts.py`, `submit`). Interrupted submissions can later be marked interrupted. Evaluation runs tests and judging in `coding-agent/src/coding_agent/evaluation/submissions.py`.

Submission evaluation is the strongest candidate for a durable queue: a queued job could survive API restarts and workers could control parallel evaluations. Kafka alone would not solve the observed challenge-read 503s, which did not involve submissions. A PostgreSQL outbox or equivalent is needed to coordinate saved submissions and published jobs; duplicate delivery, retries, idempotency and worker failure must be designed explicitly. Snapshots currently use Docker volumes on the local host, so multi-host workers also need a shared or otherwise accessible snapshot strategy.

Welcome emails and analytics could be asynchronous later. For the current single-instance deployment, a simpler durable queue may be sufficient; the load test did not establish that Kafka is necessary over another queue.

## Reproduction and cleanup

The test script is `load-tests/challenges.js`; `load-tests/run_local.py` creates isolated test containers and a temporary session. Results are saved under the ignored `.runtime/load-tests/` directory. The temporary gateway, Redis, FastAPI process and users were removed after the test. The original local gateway, Redis and PostgreSQL containers were left running.
