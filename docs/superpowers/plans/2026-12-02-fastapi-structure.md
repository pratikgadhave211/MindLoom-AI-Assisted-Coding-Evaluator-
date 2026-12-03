# FastAPI Structure Implementation Plan

**Goal:** Split the current API into readable, focused modules while preserving routes, authorization, startup command and existing behavior.

**Structure:** Keep `coding_agent.api:app` as the entry point in an `api` package. Group challenge, profile, attempt, submission, chat, turn, stream, workspace and terminal routes by responsibility. Keep request schemas and terminal helpers separate.

**Steps:**
- [x] Capture the current routes and run focused existing tests as a baseline. One terminal test already failed because its privacy-scan fixture lacks configuration.
- [x] Move application setup into `api/__init__.py`, preserving middleware, lifespan and shared ownership checks.
- [x] Move route groups and request schemas into short modules; keep each file at or below 100 lines where practical.
- [x] Split terminal authentication, output and message handling into clear helpers without changing behavior.
- [x] Keep existing `coding_agent.api:app` and `create_app()` imports and test injection working.
- [x] Split the existing authentication routes into email, Google and session modules while preserving the auth router and its tests.
- [x] Run API, authentication, workspace, chat, streaming and terminal regression tests. The focused suite passed 37 tests with five optional integrations skipped; four live gateway checks also passed.
- [x] Update the active README with the new structure.
