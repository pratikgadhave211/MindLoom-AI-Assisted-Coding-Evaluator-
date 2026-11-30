# Context Management and LangMem Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan in the current workspace. Keep code simple and commented; validate each milestone before continuing.

**Goal:** Keep coding-agent requests inside the configured model's context budget, preserve task continuity and source-backed selected memories, and retrieve relevant older information using PostgreSQL and pgvector.

**Architecture:** A Python context layer prepares a bounded request before each graph model call. It preserves original authorized records separately, selects complete message/tool groups, compacts older content, and invokes LangMem to propose memories. Application code validates scope, sources and privacy, persists records transactionally, then indexes selected memories for optional retrieval. Existing LangGraph checkpoint and approval/recovery logic remains authoritative for execution.

**Tech Stack:** Existing LangChain/LangGraph, NVIDIA or configured model, compatible LangMem version, existing PostgreSQL 17 with pgvector, Python, existing tokenizers library. No new memory service.

**Spec:** User discussion in this conversation: token-based recent history, bounded summary, LangMem selects memories, app validates and pgvector retrieves, keep code simple. Values below are provisional configuration for experiments and must be evaluated, not presented as provider limits.

## Global Constraints

- Keep user, agent, tool-call and tool-result ordering; do not split or fabricate tool-call/result groups, including pending batches.
- Never expose hidden tests, reference solutions, other users' records or evaluator-only evidence to the agent context layer.
- Preserve saved user history and existing checkpoint/volume data; no destructive database reset. Treat tool outputs and retrieved memories as untrusted data.
- Compaction does not guarantee lossless recall. Preserve original available records, pinned user instructions and evidence references. Existing tool/event outputs can already be truncated.
- No silent fallback to a guessed model window or unverified tokenizer. Report unknown usage and stop safely when an upper bound cannot be established.
- Respect current privacy checks, account for their known code false positives, avoid exposing secrets to tracing or embedding providers, and never assert masking is perfect.
- Embedding and LangMem indexing failure must not delete source records. A summary used for active compaction must be durable and validated before replacing active context.
- Preserve behavior of progress monitor, HITL, retry recovery, evaluation and the CLI; security approvals are not bypassed.

## Provisional Budget Example

For an illustrative 100k context with 20k reserved for output/reasoning, usable input is 80k. Start compaction around 75% of usable input, target below 60% after compaction, reserve recent complete groups up to 30% of usable input (24k), summary up to 10% (8k), retrieval up to 5% (4k). These are caps, not guaranteed allocations; system/tool schema and overhead count, and remaining input is a margin. Actual endpoint window, tokenizer, output cap and thresholds must be verified/configured and calibrated. If required content or one message group alone cannot fit, return a clear safe error or use a tested tool-specific reduction; do not silently drop active instructions.

## Files and Interfaces

- `coding-agent/src/coding_agent/context/budget.py` (new): `count_request(...)` and `choose_budget(...)`, token counter for complete payload, tool schemas, output reserve, safety margin and provider-specific format estimates. Reuse the locally cached NVIDIA tokenizer pattern from `submission_judge.py` only after verifying exact compatibility. Compare estimates against actual provider usage.
- `coding-agent/src/coding_agent/context/manager.py` (new): `prepare_context(...)` returns model-facing messages and status without destroying original history. Maintain pinned instructions, current user prompt, last complete groups, bounded summary and retrieved records.
- `coding-agent/src/coding_agent/context/compaction.py` (new): make a bounded, chronological summary; select candidates through LangMem `create_memory_manager` with instructions and typed schema, preserving facts vs hypotheses and source event IDs. Validate source IDs and output lengths. Do not assume selection and summary always cost a single call.
- `coding-agent/src/coding_agent/context/storage.py` (new): scope every read/write to attempt/chat; durable summaries, source references, deduplication, pending/ready indexing and bounded exact/semantic retrieval. Original available chat events and archived sanitized text are separate from evaluator tables.
- `coding-agent/src/coding_agent/graph.py`: call the context manager immediately before each model invocation, including tool loops; retain message protocol and only replace the 200k-byte guard once safe token accounting and retained-history strategy are validated. Never let a pre-compaction byte check prevent all later calls; apply a separately configured storage safety bound where appropriate.
- `coding-agent/src/coding_agent/tools.py` and `tool_policy.py`: define an on-demand read-only `search_memory` tool with a bounded query; backend resolves attempt/chat scope from authenticated runtime rather than model arguments. Route it through the existing security and output guards, not the workspace shell. Include its schema in token accounting and its calls in existing progress limits.
- `coding-agent/src/coding_agent/agent.py` and `main.py`: supply context dependencies to IDE and CLI without bypassing the existing safety, approvals and checkpointer.
- `coding-agent/src/coding_agent/memory.py` and `attempts.py`: provide stable source-event IDs and authorized event linkage; current events do not always include full tool outputs or exit codes. Save only available privacy-protected data, mark missing/truncated evidence, distinguish per-turn event IDs from database primary keys, and do not mine `predictometer_events` or submissions as agent memory.
- `coding-agent/src/coding_agent/config.py`, `.env.example` if appropriate, `pyproject.toml`: configure model window/reserve, token counting, extraction model and embedding backend without logging secrets. Verify a compatible LangMem release and NVIDIA structured tool calling before changing pinned dependencies.
- `coding-agent/compose.yaml` and database migration: provide a pgvector-enabled PostgreSQL 17 image compatible with the existing volume; check backup/restore first, create extension and tables without dropping old data. Run migration explicitly on test database before applying to an existing deployment.
- `coding-agent/tests/test_context_*.py` and benchmark fixtures: budget, memory selection, pairing, compaction, source validation, retrieval, failures, multi-tenant isolation and resume. Note this repo ignores new tests under `/coding-agent/tests/` unless explicitly tracked.
- `coding-agent/README.md`: configuration, privacy limits, retention, data migration, costs and test instructions.

## Phased Work

### 1. Compatibility and evaluation spike
- [ ] Verify configured NVIDIA endpoint context limit and structured-output/tool-calling support; inspect installed LangChain/LangGraph versions and resolve a compatible LangMem release in an isolated test environment without altering the user's pinned environment.
- [ ] Test `create_memory_manager` on a fictional coding conversation, measuring selected memories, source-ID validity, latency, model calls and missed constraints. Treat extraction and summary as potentially separate calls.
- [ ] Confirm cached tokenizer availability and validate estimate vs reported input usage with representative prompts and tool schemas. If unavailable, use an explicitly conservative configured bound or fail safely.

### 2. Budget and message integrity
- [ ] Write tests for full input + tools + reserve, variable-size history, 30%-by-token recent budget, giant single user input and giant tool result.
- [ ] Implement bounded message selection preserving system/current user and complete assistant/tool groups across pending and completed calls; apply pre-call checks within one turn as well as across turns.
- [ ] Ensure the existing 200k-byte check cannot make compaction unreachable; preserve a safe storage cap independent of active context and test resume and HITL continuity.

### 3. Compaction and source-backed extraction
- [ ] Test bounded batch summarization, summary length, original constraints, facts vs hypotheses, invalid event IDs, failure/retry and no deletion of source history.
- [ ] Implement durable summary plus LangMem candidate extraction. Ensure source event IDs are actual database primary keys and the candidates are limited to the authorized supplied batch; `append_chat_event` currently does not return IDs.
- [ ] Atomically persist a validated summary/cursor before changing the active view. If summary or persistence fails, preserve prior state and use a tested safe fallback rather than losing information.

### 4. pgvector and retrieval
- [ ] Verify PostgreSQL 17 pgvector image and extension using an isolated database; document backup/restore and demonstrate existing checkpoint volume survives a non-destructive compatible upgrade.
- [ ] Add scoped memory and source-link tables, embedding status and idempotent writes. Only protected selected records are sent to embedding service; make embedding choice configurable after a small measured local/hosted experiment.
- [ ] Implement bounded exact lookup and semantic retrieval on explicit need, via a read-only `search_memory` tool for the agent; the model can choose a query but cannot choose a chat, attempt, user or evaluator scope. Filter by authorized server-side scope before returning results and exclude evaluator data. Start with exact vector search for small datasets; consider ANN only after measurement.
- [ ] If embedding/indexing fails, retain saved records and allow exact lookup; do not assume a fire-and-forget task survives a restart. Add durable retry if background processing is used.

### 5. End-to-end validation
- [ ] Test persisted history vs active context, oversized results, multiple tool calls, mid-turn compaction, restart/crash, duplicate requests, missing source events, unauthorized chat access, injection and sensitive text, stale results and provider failures.
- [ ] Compare baseline and new behavior on the same small challenge fixtures: constraint retention, failed-approach recall, tool protocol validity, task result, tokens, compaction latency, embedding/model calls and storage size. Report limits and no unsupported production-ready claims.
- [ ] Run focused backend tests and, only if UI changes, relevant frontend checks. Do not restart or alter the user's existing database without necessity and appropriate data protection.

## Storage Capacity and Per-Chat Rules Added After Review

The user requested queueing new vector appends at 70% overall storage usage and reserving at most 10% of total configured storage for vector memory. For the first implementation, define the storage pool explicitly as the filesystem or allocated database volume holding PostgreSQL; measure actual free/used space there, including checkpoints, WAL, and other data. Reject startup of this policy if the storage capacity is unknown rather than inventing a denominator. Where Docker Desktop exposes only underlying host/VM shared storage, clearly report which real filesystem is measured and that its occupancy includes other consumers.

- Maintain distinct `context_memories` (protected text, chat/attempt scope, indexing state), `context_memory_sources` (real validated source event IDs), and `context_embeddings` (vectors and vector indexes). Measure all context-memory relations, indexes, TOAST and queue using PostgreSQL relation size functions; distinguish these from raw disk use and WAL. Calculate the complete context-memory admission budget as 10% of configured total pool capacity, with separate headroom for WAL and maintenance.
- At >=70% pool usage or when estimated vector admission exceeds the 10% vector allowance, stop normal embedding appends. Queue references to already durable eligible records in a bounded PostgreSQL outbox with attempt/chat scope, idempotent key, status, retries and lease. One worker per queue claims jobs safely; return unavailable/backpressure if the queue or database cannot safely persist more, not a false success.
- Select old same-chat records for consolidation subject to the user's explicit retention policy. Pin active constraints; combine duplicate or older compatible memories while preserving source references, conflicts, timeline and explicit hypothesis labels. Save and verify replacement summaries and source links before retiring any old vectors; keep user chat, original source records, checkpoints and evaluator reports unless the user has separately authorized a retention policy.
- A maintenance consolidation may need small temporary writes even while normal appends are paused. Reserve space first; if insufficient, leave records intact and alert for capacity. A replacement summary may remain text-only and queued for embedding until safe. Delete/retire vectors only when the replacement is durable and policy permits. Ordinary PostgreSQL deletion does not guarantee immediate operating-system disk reclamation; measure actual storage after maintenance, and do not assume compaction freed enough space.
- Use a lower, configurable resume threshold (initial test value 65%) and require both pool usage below it and vector usage below budget, including growth reserve. If other workloads keep storage above threshold or storage data is unavailable, keep appends paused, rate-limit maintenance retries and alert; do not repeatedly summarize unrelated data or delete essential records.
- The 10% limit is an application admission budget, not a guaranteed hard filesystem quota: relation accounting, concurrent operations, WAL, index maintenance and temporary writes can overshoot. Serialize admission and reserve capacity to reduce overshoot. A strict hard physical 10% limit requires an independently enforced storage design; do not represent this logical budget as that guarantee.
- Retrieval is chat-scoped by default: current workspace may be shared by chats, but each memory and source belongs to one attempt and chat. Scope values come from authenticated server state, never model-supplied IDs. Enforce matching source links, append ownership filters to every search, and exclude hidden evaluator data. Current API has a shared token and no per-user authorization; do not claim multi-user security until identity, ownership checks and adversarial cross-chat/user tests exist.
- Keep complete tool call/result groups and current instructions in the active view; do not expose privileged or raw unscanned archival data to LangMem, embedding models, retrieval, traces, or the user. Existing PII scanner can corrupt code and miss secrets; validate and quantify limitations before enabling with real data.

### Additional implementation tasks

- [ ] Add `context/capacity.py` for pool and vector-size measurements, the 70% pause rule, 10% admission budget, configurable resume threshold and per-attempt limits; no network or LLM on the ordinary counter path.
- [ ] Add a durable bounded indexing queue and serialized admission/consolidation worker in `context/storage.py` or a small focused worker module; idempotently recover leased/incomplete jobs after restart. Ensure queue payloads reference sanitized existing records and do not copy source secrets.
- [ ] Add compaction/consolidation selection in `context/compaction.py`; LangMem proposes useful source-linked memory candidates, while deterministic code checks scope, actual source IDs, policy, size, deduplication and byte admission. Preserve pinned constraints and original source records.
- [ ] Test: below/at/above 70%; below/at/above 10%; unavailable disk metrics; queue full; simultaneous writes and worker restart; replacement embedding fails; summary persistence fails; insufficient free space for cleanup; unrelated disk use; deletion not reclaiming disk; successful restart only after both thresholds recover.
- [ ] Test: two chats in one workspace and two attempts; each retrieval can see only its own records, model-supplied IDs cannot widen the search, and hidden evaluator records never enter agent memories. Clearly gate production multi-user claims on actual user authentication and authorization.
- [ ] Add an operational runbook for backup/restore, storage monitoring/alerting, low-space response, approved retention and recovery. Do not use destructive Docker or database commands during implementation without an explicitly authorized target and data-protection plan.
