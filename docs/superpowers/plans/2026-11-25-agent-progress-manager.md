# Agent Progress Manager Implementation Plan

**Goal:** Detect repeated failures and control tool calls, active time, and estimated usage while reusing the current human approval flow.

**Architecture:** Keep LangGraph's current model/tool loop and add small local budget and repetition checks. Reuse the existing interrupt, approval endpoint, event stream, and approval card for both tool permissions and run continuation, with distinct request types and decisions. Preserve conversation, recovery history, and cumulative usage across approvals.

**Tech Stack:** Python, LangGraph, existing PostgreSQL checkpointer, FastAPI, React.

## Rules

- Count every executed tool call; pause before call 51 and on the existing 25-model-call safety boundary.
- Allow 300 seconds of active time per allowance; pause the timer during every approval wait. A timeout during a running operation requires cancellation/reconciliation before continuation.
- Detect identical tool name and validated arguments with repeated equivalent failures; consider known workspace changes and allow corrected inputs. Start progress decisions after five model calls; provide feedback before escalating at ten repeated failures.
- On any approved HITL decision reset the current allowance counters, repetition warning and active timer. Preserve chat, checkpoints, execution/recovery records and lifetime totals. Tool approval applies only to its exact call; continuation approval does not approve a tool.
- Update the displayed usage estimate every five model calls using available per-call data. Preserve cumulative totals and show unknown when usage or pricing is unavailable. This is not a hard dollar cap.
- Denied, expired, or unavailable continuation approval stops with an evidence-based fallback, including unknown tool outcomes where needed.
- LangGraph restarts an interrupted node; do not place non-idempotent work before an interrupt or replay interrupted side effects.

## Files

- `coding-agent/src/coding_agent/graph.py`: budget checks, bounded progress state, feedback, and no-side-effect continuation interrupt; keep model/tool message IDs valid.
- `coding-agent/src/coding_agent/agent.py`: pause/resume and active-time accounting; retain interrupted-tool recovery.
- `coding-agent/src/coding_agent/attempts.py`: reuse one approval handler; distinguish tool-permission and run-continuation requests while preserving single-use IDs.
- `coding-agent/src/coding_agent/api.py` and `cloud-ide-reference/client/src/components/AIPanel.jsx`: minimally extend existing approval payload/card only if needed for request type and friendly reason.
- `coding-agent/src/coding_agent/container_workspace.py`: bounded operation cancellation only as required for real deadlines; preserve unknown outcome when effects cannot be established.
- `coding-agent/tests/`: add focused behavior tests; existing tests directory is ignored by this repository's Git configuration.

## Tasks

1. Write and run failing tests for repeated calls, corrected arguments, known workspace changes, feedback and escalation. Add the smallest local progress function and checkpointed state needed to pass.
2. Write and run tests for per-allowance model/tool limits, mid-batch stop, matching tool messages, reset after each approved HITL, and cumulative usage. Add checks before each operation.
3. Test and implement one typed approval path for tool permission and continuation; verify reject, timeout, stale/replayed approval and exact-call authorization. Use a deterministic, evidence-based friendly message.
4. Test and implement active-time accounting and operation timeouts. Verify a deadline during a running command does not silently replay the command; preserve uncertain outcomes.
5. Test and implement per-five-model-call cost reporting with supplied token data and pricing; report unavailable when necessary, and retain lifetime totals on reset.
6. Test interrupted tools, reconnect/approval replay, LangGraph recursion limits, and the factual fallback. Run focused backend and UI checks; report measured behavior and remaining limitations.
