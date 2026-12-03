# Challenge API arrival-rate test — 3 December 2026

## Result

- **1,000 simulated arrivals per minute: passed the configured checks.** k6 completed 1,001 measured challenge requests with zero failures and zero dropped iterations. Successful-request p95 was **78.79 ms**; p50 was **54.99 ms**. One extra successful request was used to warm the cache before measurement.
- **5,000 simulated arrivals per minute: failed and stopped early.** The run completed 1,681 measured requests: 1,488 HTTP 200, 192 HTTP 503 and one request timeout. It also recorded 284 dropped iterations. Successful-request p95 was **5,881.92 ms**; p50 was **3,656.92 ms**. The overall HTTP error rate, including the successful setup request, was approximately **11.47%**. The run was aborted after about 28 seconds and did not complete a full minute.

The thresholds were p95 under 500 ms for successful requests, under 1% HTTP failures, and zero dropped iterations. The test stopped early if the failure rate exceeded 10% after the initial observation period.

## What was actually simulated

Each arrival made one authenticated request to `GET /agent-api/challenges`; it did not log in, open a workspace, call the coding agent, or submit. All simulated arrivals shared one temporary test account and session. Thus, these results describe **request-flow arrivals**, not thousands of unique accounts or 1,000/5,000 simultaneously active people.

The test used k6's constant-arrival-rate executor, a separate Kong gateway and dedicated rate-limit Redis with a high test-only bucket, the existing local FastAPI code, local PostgreSQL session checks, and the existing challenge-cache Redis. The original gateway limits were unchanged. Redis was warmed before each measured batch. The 1,000 and 5,000 batches ran one minute apart sequentially; the latter was interrupted by its safety condition.

All services and the load generator shared one development computer. k6 was limited to two CPUs and 1 GiB of memory. These results do not establish production or EC2 capacity. Dropped iterations mean k6 did not start all planned arrivals; either generator capacity, slow requests, or both could contribute. Active virtual users are not the same metric as arrivals per minute.

The measured response-time metric is k6 sending + waiting + receiving duration. It excludes initial connection setup and browser rendering. p95 values above include only successful measured requests; the error rate is evaluated separately. No model calls or production user data were involved.

## What remains unknown

The 5,000/minute batch had 503s and a timeout, but the test did not capture enough gateway/backend error details, CPU, memory, connection-pool telemetry or upstream timing to identify the source. The result does not prove that Kafka or any particular component caused the failure. Next, capture those measurements and test with an independent load generator before deciding on a scaling fix.

## Reproduction and cleanup

The arrival-rate scenario is `load-tests/arrivals.js`; the test harness uses `load-tests/run_local.py --arrivals`. Raw k6 summaries and logs are stored under the ignored `.runtime/load-tests/` directory. Temporary test accounts and containers were removed after the run.
