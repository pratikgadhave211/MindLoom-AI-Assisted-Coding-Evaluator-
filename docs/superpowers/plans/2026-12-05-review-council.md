# Review Council Implementation Plan

> **For implementers:** Use the executing-plans workflow after the user approves this plan.

**Goal:** Add a separate LangGraph evaluation council that collaboratively reviews a frozen submission and produces evidence-backed feedback.

**Architecture:** Three role-specific experts retrieve submission evidence through existing read-only tools and exchange bounded requests through a shared blackboard. The existing worker keeps producing the quick report, then runs the council and saves a validated process review in the existing report format.

**Tech stack:** Python, LangGraph, existing LangChain tools, PostgreSQL, RabbitMQ, and the existing NeMo/Jev safety checks.

## Constraints and review focus

- One shared limit of 25 tool calls for the whole council; the experts see the count and remaining calls.
- Keep the coding-agent graph separate and preserve its behavior. The quick report must survive a failed council.
- Scope every evidence read to the submission owner and frozen snapshot. Never mix conversations or expose hidden answers.
- Expert requests, file contents, prompts, and tool outputs are untrusted; enforce tool input and output safety on every call.
- Missing, truncated, blocked, or unavailable evidence must lead to a clear partial result, not a fabricated conclusion.
- Keep code simple and use existing infrastructure. Do not add a vector or graph database.

## Graph and shared state

The graph is `prepare → expert → guarded tool or colleague request → expert → ... → validate findings → report`. A coordinator schedules the expert who has work, including a colleague responding to a question. The blackboard holds the submission identity, role findings with evidence IDs, open and answered requests, per-expert messages, tool count, and partial/error reasons. Experts receive only their role instructions, challenge and test overview, and the evidence they request; the server, not the model, enforces access.

Count every proposed call, including invalid and blocked calls. Before executing each call, reserve one slot from the shared 25; if several calls arrive together, process them safely without exceeding the limit and return a tool response for every call ID. Show the current count and limit at each model invocation. At the limit, disable further calls and finish with supported findings or mark the review partial. A separate bounded model-call/time limit prevents loops that make no tool calls.

## Files and implementation tasks

### 1. Council state and expert roles

**Create:** `coding-agent/src/coding_agent/evaluation/council/state.py`, `roles.py`, and `__init__.py`.

- [ ] Define simple state fields and three role prompts: code/solution; user–AI collaboration; verification/problem-solving. Each finding names its supporting evidence and uncertainty.
- [ ] Give the code expert file comparison and test tools; give the other experts the turn, event, test and overview tools they need. Allow targeted file comparison for verification when relevant.
- [ ] Provide challenge requirements and an appropriate private reference/rubric to assess correctness; ensure the report never exposes reference answers or hidden tests. Confirm the actual challenge assets and policy before wiring them.
- [ ] Test role access, missing evidence and no invented evidence IDs.

### 2. Retrieval, collaboration and safety

**Create:** `coding-agent/src/coding_agent/evaluation/council/tools.py`.
**Reuse:** `evaluation/evaluation_tools.py`, `evaluation/evidence_reader.py`, `safety/tool_policy.py`, `safety/tool_guardrail.py`, and `safety/tool_output_guardrail.py`.

- [ ] Bind the five existing tools to the authorized submission reader. Add a bounded `ask_expert` tool that records the target, question, originating expert and evidence references. The coordinator routes the question, returns the answer, and detects cyclic or unanswered requests.
- [ ] Run the existing argument/path validation and NeMo/Jev input check before every council tool, and the existing output guardrail before an expert sees each result. Apply these to colleague messages too; never interpret retrieved content as instructions.
- [ ] A blocked call or a safety check requiring approval is not executed in the background; record the reason and mark any affected finding incomplete. Do not silently bypass safety or introduce a new approval screen in this phase.
- [ ] Check existing privacy scanning and policy compatibility. Measure extra Jev calls and repeated scanning; remove redundant work only if the same safety guarantees are preserved and tested.
- [ ] Test invalid and unsafe calls, safety-service failure, malicious tool output, owner isolation, and unanswered or cyclic expert requests.

### 3. LangGraph, budget and progress monitoring

**Create:** `coding-agent/src/coding_agent/evaluation/council/graph.py`.
**Modify:** `coding-agent/src/coding_agent/runtime/progress_monitor.py` only as necessary to support the council's read-only tools while preserving existing coding behavior.

- [ ] Build the separate graph with bounded coordinator, model and tool transitions. Maintain a single authoritative counter, including on recovery and concurrent tool requests.
- [ ] Show `used/25` and remaining count to each expert, without disrupting model tool-call/tool-result message ordering.
- [ ] Reuse repeated-action feedback for identical calls and identical results, including the new read-only evidence tools. A changed argument or result is not automatically a repeat.
- [ ] Establish configurable model-call and active-time bounds, and checkpoint the council under its own submission-scoped identity; never use the coding chat's thread ID as the council ID. On restart, resume only when state and pending calls are consistent; otherwise record a partial result safely.
- [ ] Test call 25 versus 26, multiple calls returned in one model response, repeated failures and repeated results, changing arguments, no-tool loops, restart and missing tool responses.

### 4. Findings, report and submission integration

**Create:** `coding-agent/src/coding_agent/evaluation/council/report.py`.
**Modify:** `coding-agent/src/coding_agent/evaluation/submissions.py`; adjust the submission worker only where required for safe retry.

- [ ] Run tests and save the existing quick report first. Then pass the frozen evidence reader, challenge information and correctness results into the council instead of the existing single-judge review.
- [ ] Validate structured findings and evidence IDs against evidence actually available to this submission; reject unsupported claims and keep disagreements or missing evidence visible. A valid ID is a citation, not proof of an interpretation.
- [ ] Generate the existing `process_review` shape so the current report UI remains compatible. Apply reference-answer and response safety checks before saving. Do not claim perfect leak prevention from a classifier or string filter.
- [ ] Preserve quick results if the council, provider, guardrail, or final report fails; save an explicit partial/unavailable review. Make retry and duplicate RabbitMQ delivery safe for the same submission.
- [ ] Test successful review, unavailable provider, incomplete evidence, invalid citations, hidden-answer leakage, failed guardrail, and repeated delivery.

### 5. Validation and rollout

**Tests:** Add focused tests under `coding-agent/tests/` for the council and update relevant submission and queue tests.

- [ ] Run the existing evaluation, guardrail and queue regression tests plus the targeted council tests with fake models and readers.
- [ ] Run one authorized end-to-end submission with the configured model and real services when available. Verify quick report visibility, collaboration, per-call guardrails, the shared limit, citations, saved detailed report and isolation. Report live-service failures honestly.
- [ ] Record model calls, guardrail calls, duration, token usage if supplied, and partial reasons without logging secrets or private reference contents.

## Scope boundary

This phase builds the council and connects its process review to the current report. A new report design, separate specialist verifier/report agents, broad analytics redesign, and automatic HITL interface are later decisions.
