# Coding Agent — Isolated Workspace Prototype

This version checks a prompt with Jev and lets an OpenRouter, Groq, or NVIDIA model list, search, read, and edit files and run commands and tests in a separate Docker workspace.

## Source layout

The PostgreSQL code lives in `src/coding_agent/database/`. Its `migrations/` folder
contains versioned SQL; run `python -m coding_agent.database.migrate` from this
directory to apply pending changes. Opening agent memory also applies pending
migrations. Older workspaces remain unassigned until their ownership is
explicitly migrated; new signed-in attempts record their owner.

The frontend provides `/problems` for challenges and `/profile` for the signed-in
user's progress, UTC submission activity and reports. A challenge is counted as
solved when any completed submission passes. The "checks passed" percentage is
the average for the latest evaluable submission of each attempted challenge;
it is not a probability of success or an AI-process score. Missing results are
excluded. Older unassigned attempts are not included.

## Challenge cache

`docker compose up -d redis` starts a local, disposable Redis cache on
`127.0.0.1:16379`. FastAPI uses this address by default; set `REDIS_URL` in
`.env` to use another Redis server. Install the project dependencies after an
update so the `redis` Python package is available.

Only the shared challenge catalog and public question details are cached.
User progress, reports, workspace files and hidden challenge data are not
stored in this cache. Authentication still happens before a cached response.
Entries expire after 300–360 seconds; the random part spreads refreshes.
Per-key locks limit duplicate refreshes, and the cache uses LRU when it is full.
If Redis is unavailable, a limited number of requests can read the source
directly; excess requests receive a temporary error.

After changing challenge data directly, either wait for the cache TTL or
remove the affected `mindloom:cache:v1:challenges` and
`mindloom:cache:v1:challenge:<id>` keys. Future challenge-edit endpoints must
invalidate these keys after saving. For an urgent deactivation, invalidate the
cache immediately and verify the challenge is no longer served. This simple
cache does not yet coordinate concurrent edits with cache refreshes.

## Experimental local API gateway

The `gateway` Compose profile adds Kong and a dedicated Redis for IP-based
request rate limits. It is separate from the challenge cache. Start it from
this directory with `docker compose --profile gateway up -d --build gateway`.
Kong listens on `127.0.0.1:18000`; its Admin API is disabled. Keep FastAPI
running on port 8000. Kong connects to `host.docker.internal:8000`, which must
be reachable from the Docker container on your computer.

Vite routes API requests through Kong by default. To debug FastAPI directly,
set `$env:MINDLOOM_GATEWAY = '0'` in the terminal before starting Vite. Restart
Vite after changing this setting. Configured limits are development starting values, not measured
production settings. The gateway limits IP addresses, not authenticated users;
with Vite in front, local requests may all appear to come from the same proxy.
Kong checks protected requests by asking FastAPI to verify the existing session.
FastAPI still checks authorization and workspace ownership. Login, signup,
refresh, logout and the Google login endpoints remain reachable before sign-in.
For WebSocket handshakes Kong checks the session through the existing refresh
endpoint; FastAPI then checks session ownership as before. If the authentication
service is unavailable, Kong returns 503. These checks add a backend request to
each protected call and are not cached, so revocation takes effect immediately.

The current setup is not production-ready: direct FastAPI access can bypass the
gateway, proxy IP trust and HTTPS must be configured, and Redis persistence is
not a guarantee against all loss of recent counters. LLM-token limits remain
separate work.

The default local Google OAuth callback goes directly to FastAPI on port 8000,
so that callback currently bypasses Kong. To route it through Kong, first add
`http://localhost:5174/agent-api/auth/google/callback` to the Google OAuth
client's authorized redirect URIs, then set that exact URL as
`GOOGLE_REDIRECT_URI` in `.env` and restart FastAPI. Keep the existing value
until the new URI is registered in Google Cloud.

```text
src/coding_agent/
├── graph.py          # LangGraph state, nodes and routing
├── nodes/            # Individual graph node implementations
├── runtime/          # Model, validation, progress and tracing helpers
├── tools/            # Model tool definitions and workspace operations
├── safety/           # PII detection, guardrails and secret handling
├── context/          # Experimental token budget, compaction and memory
├── evaluation/       # Predictometer, submission checks and reports
├── profile.py        # User-scoped profile statistics and saved reports
├── _compat/          # Compatibility modules for earlier import paths
├── api/              # FastAPI setup and routes grouped by feature
├── auth/             # Login, signup, session and Google authentication
├── agent.py          # Runs an agent turn and streams events
├── attempts.py       # Attempt, chat, submission and workspace coordination
├── memory.py         # PostgreSQL checkpoint and chat-event storage
└── container_workspace.py  # Docker workspace lifecycle and execution
```

Earlier design documents are in `docs/archive/`; active plans remain under `docs/superpowers/` and the project-level `../docs/` directory.

## Setup on Windows PowerShell

From this folder, with Python 3.11 or newer:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
python -m spacy download en_core_web_sm
```

The experimental prompt privacy scanner requires cached GLiNER files. Download
these once before starting the agent (the PII model is about 1.16 GB):

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download('urchade/gliner_multi_pii-v1', revision='1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d'); snapshot_download('microsoft/mdeberta-v3-base', revision='a0484667b22365f84929a935b5e50a51f71f159d', allow_patterns=['config.json','tokenizer_config.json','spm.model'])"
```

New prompts are scanned locally by Presidio, spaCy, custom rules and GLiNER
before chat storage and model calls. Models are loaded once per backend process
on the first scan and reused. Detected values are replaced with placeholders.
For IDE turns, secrets are encrypted in memory until the turn ends. The agent
can request a controlled write of a secret placeholder to the workspace root
`.env`; secrets are unavailable after the turn or a backend restart. The
workspace and tool outputs are not yet protected from reading `.env`, so use
fictional secrets only until tool and network protections are implemented.
Missing models or a scanner failure block the prompt. The input filter ignores
organization detections, partial-word person matches, and common generic coding
roles; this reduces false positives but can miss sensitive information. Broad
PII scanning is applied to prompts, not coding-agent tool results or responses.
Retries use a keyed fingerprint derived from `AGENT_API_TOKEN`; changing that
token prevents matching old fingerprinted requests.

After the privacy scan, the `input_guardrail` graph step runs NeMo input
actions for prompt validation and a separate Jev security-risk question. This
records the rule status, Jev status, risk score, 0.55 threshold and flag in the
graph trace and backend log. Scores strictly above 0.55 are flagged and receive
a general response without calling the coding model. An unavailable score has
an unknown flag.
If Jev or NeMo is unavailable, the step reports that status and the agent
continues. Restart
the backend after installing the new dependency.

The NeMo configuration lives in `guardrails/config.yml` and `guardrails/rails.co`.
Jev receives the policy in `guardrails/input_policy.txt`; edit that file to
review or change the security question. Adding a policy does not by itself make
the input rail enforce it.

### Tool approval

Before each agent tool call, the tool policy validates the tool name, arguments,
and relative path. `run_command`, `run_tests` and `set_env_secret` require approval in the
IDE; other valid tools may continue automatically after the risk check. A blocked or rejected call is
returned to the agent as a tool result. Approval expires after five minutes,
and a backend restart interrupts the pending turn rather than silently replaying
it. A resumed user request must inspect the workspace before trying again.

After the hard checks, NeMo runs the tool-input flow configured by
`guardrails/config.yml` and described by `guardrails/tool_input_policy.txt`.
It masks known credential patterns before sending the request and tool arguments
to Jev. A tool-risk score above 0.55, or an unavailable check, requires approval;
the existing hard blocks and approval requirements take priority. The threshold
is provisional and has not been calibrated for tool calls. The check runs again
after approval, so it can add another model request. PII detection is imperfect.

Approval uses the current shared API token; it is not per-user authentication.
Approval does not make shell commands, test code or network access safe.

### Tool output guardrail

Before a tool result is returned to the coding model, the output guardrail limits long
results, masks known key formats and explicit credential assignments, and uses the NeMo tool-result flow with
Jev and `guardrails/tool_output_policy.txt`. Results that are flagged or cannot
be checked are withheld. The 0.55 risk threshold is provisional and needs testing
against labeled tool-output examples. Results over 12,000 characters retain the
beginning and end only. Tool internals are not traced before this check; other
trace data can still contain sensitive information that detection misses. Names,
emails, and unrecognized secrets in workspace output may be sent to Jev and the
model. Use fictional secrets while testing this protection.

The progress manager pauses for continuation after 50 tool calls, 25 model calls,
or five minutes of active work. Ordinary tool approval does not reset those limits.
After three identical outcomes in the recent tool window, the pending repeat is
not run: the model gets a progress-monitor result and can stop or choose a different
action. If it keeps proposing repeated actions after three warnings, the run stops.
Set `MODEL_INPUT_PRICE_PER_MILLION` and `MODEL_OUTPUT_PRICE_PER_MILLION` in `.env`
to record a model-cost estimate every five model calls; without prices or provider usage,
cost is unavailable. Usage updates do not appear as chat commentary. Jev costs are
not included. Workspace commands are capped by the remaining active time, but a
model or guardrail request already in progress can exceed the overall deadline.

### Agent response guardrail

Progress updates and final model responses have known credential patterns redacted and are
checked by the separate NeMo/Jev response policy before the graph stores or
publishes their text. A failed or unavailable check withholds the response.
Simple evidence warnings cover some claims about passed tests and file edits;
they do not verify every claim. The 0.55 threshold is provisional, and the
credential patterns can miss secrets. Provider model calls are not traced
before this check; other trace data still needs privacy review.

Set `OPENROUTER_API_KEY` and optionally `TYPESAFE_API_KEY` in the local `.env` file or in your environment. Environment variables take priority. Never commit the keys or paste them into a prompt. The default model is `openrouter/free`; optionally set `OPENROUTER_MODEL` to a specific free model ID ending in `:free`.

To use Groq instead, set these values in `.env`:

```text
MODEL_PROVIDER=groq
GROQ_API_KEY=your-groq-api-key
GROQ_MODEL=openai/gpt-oss-120b
```

The Groq model value is optional and defaults to `openai/gpt-oss-120b`. Groq hosts the model and its free plan has account-specific limits. To switch back, set `MODEL_PROVIDER=openrouter`. Restart the agent API after changing providers.

To use NVIDIA Nemotron, set `MODEL_PROVIDER=nvidia` and `NVIDIA_API_KEY` in `.env`. The default is `nvidia/nemotron-3-ultra-550b-a55b`; `NVIDIA_MODEL` can override it. The NVIDIA-hosted API has its own account and usage limits.

## Conversation memory

The agent uses LangGraph's PostgreSQL checkpointer to save conversation messages and graph state. The database also stores the workspace volume name for each conversation; repository files and installed dependencies stay in Docker volumes, not PostgreSQL.

Set `POSTGRES_PASSWORD` and `CHECKPOINT_DATABASE_URL` in `.env`. For the provided Compose setup, the local URL has the form `postgresql://agent:YOUR_PASSWORD@127.0.0.1:15432/agent_checkpoints`. Use the same password in both settings, keep it private, and do not change it for an existing database volume without updating PostgreSQL separately.

Start Docker Desktop, then start the checkpoint database:

```powershell
docker compose up -d --wait
```

Run the agent normally for a new conversation. It prints a `Conversation ID` and accepts one prompt. To continue with the same history and workspace in a later run, copy the printed ID:

```powershell
python -m coding_agent.main --thread-id YOUR_CONVERSATION_ID
```

Keep the PostgreSQL volume and the printed workspace volume to retain the conversation and its files. `docker compose down` stops the database without deleting its volume; do not add `-v` if you want to keep memory. Checkpoints can contain prompts, model responses, tool inputs, and tool output, so protect access to the database.

If a prior turn was interrupted while tools were pending, the agent records their outcome as unknown and lets the model inspect the saved workspace on the next prompt. It does not blindly replay those tools. This local setup is not yet user authentication or a multi-user production service.

As a prototype limit, the agent stops before another model call if serialized conversation history exceeds 200,000 UTF-8 bytes. This is not a token count; a model may have a smaller context limit. The agent does not silently delete old messages.

When the TypeSafe key is set, the user's prompt is sent to Jev to score whether it relates to software development. The score is advisory: the prompt still goes to the coding model, including when Jev is unavailable. Jev and the chosen model provider receive the prompt.

## LangSmith tracing

Set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, and `LANGSMITH_PROJECT` in `.env` to send the graph, model calls, and workspace tool calls to LangSmith. For example, the project name can be `agentic ide tracing`. The agent reads these settings from `.env`; process environment variables take priority. Set `LANGSMITH_TRACING=false` to turn tracing off. Keep the API key private.

Each requested tool appears under its own name, such as `read_file` or `run_tests`, in the workflow trace. Multiple tools in one model response still run one at a time.

Traces can contain prompts, model messages, tool inputs and outputs, repository contents, and command output. Only enable tracing for content you are allowed to send to your LangSmith workspace. The test suite disables live tracing and does not send test data to LangSmith.

The predictometer evidence collector records newly accepted prompts, tool names and paths, editor saves, and terminal openings by attempt. Older tool-limit events remain in saved history. A repeated request ID is counted once, including across chats and reopening. The collector does not backfill older attempts, track unsaved editor drafts, or reliably identify file changes made through the terminal or agent commands; these activities make the evidence incomplete. Evidence records do not contain file contents. The prompt limit is not enforced.

`predictometer_rules.py` looks for a relevant file read, changes to expected files, configured literal text added by a change, and historical tool-limit events. It does not consume test results. File paths and text matches are clues rather than correctness checks; an alternative valid fix may not match. `predictometer.py` combines at least two available, current signals using provisional weights; the resulting score is not a calibrated probability. The IDE refreshes the experimental score through the attempt-scoped API.

When a Jev key is configured, the agent starts a background assessment after each accepted turn and after an editor save or terminal disconnect when a saved chat prompt exists. One request asks separately about the prompt direction and the code, using the prompt counter, challenge guidance, original code, reference patch and current workspace files. Results are stored against the prompt's turn; older results do not replace newer prompts, and later recorded edits mark the code result stale until refreshed. This request is separate from the existing Jev coding-request sanity check. The local challenge's 10-prompt limit is an example, not an enforced limit. The hosted provider receives the user prompt, relevant code and author guidance; review its data handling for real challenges. No cross-encoder is connected.

## Submitting a challenge

After entering the API token, select **Secure, searchable blog posts** from the challenge list to open a new workspace. Existing workspaces retain their original challenge; choose **Continue previous workspace** to reopen the latest one. Open the challenge panel for the full question. Save editor drafts and disconnect the terminal before pressing **Submit**. The authenticated `GET /challenges` endpoint supplies the list.

Submission freezes a separate Docker volume, runs visible tests without network access, and runs behavior checks from a separate checker container on an internal Docker network. The report shows correctness separately from AI-assisted process feedback. Visible tests are candidate-controlled and are identified as such. A test environment failure is reported as unavailable, not a failed solution. A repeated submission request ID refers to the same submission. If the API is interrupted, an unfinished submission is marked interrupted when the attempt reopens; create a new submission to retry.

The Review Council uses the NVIDIA-hosted `nvidia/nemotron-3.5-bolt-e4b` model when `MODEL_PROVIDER=nvidia`. This is separate from `NVIDIA_MODEL`, which continues to select the coding and report model. The council uses the matching tokenizer and downloads only that file on its first run if it is not cached. To prepare the cache manually:

```powershell
python -c "from huggingface_hub import hf_hub_download; hf_hub_download('nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16', 'tokenizer.json')"
```

The judge sends the challenge, example reference patch, submitted code diff, selected chat events and behavior outcomes to NVIDIA. Judge tracing is disabled to avoid sending the reference to LangSmith. A missing tokenizer, unsupported model, invalid response or provider error leaves process feedback unavailable; correctness results remain available. Token statistics show only provider-reported usage and can be partial. Tool output and terminal activity are not completely captured, and the report cannot reliably attribute every line to the user or agent.

Snapshots are retained in Docker volumes named `coding-agent-submission-<id>` so they can be associated with saved reports. Remove a snapshot only after confirming the corresponding report is no longer needed. The bundled reference and behavior checks are local development examples stored in this repository, so they are not secret. Production assessments require private challenge storage, stronger isolation and independent security review; Docker and the single local API token do not provide multi-user security.

```powershell
python -m coding_agent.main
```

Start Docker Desktop before running the agent. The workspace image was built from the existing local `agentic_ide_evaluator-code-server:latest` image, which already has Python, Flask and pytest. To rebuild it after runner changes:

```powershell
docker build -f docker/Dockerfile.workspace -t coding-agent-workspace:latest .
```

Enter a prompt such as `Inspect and fix the authorization bug in the project`. For a new conversation the program creates a fresh attempt workspace; with `--thread-id` it reopens that conversation's saved workspace. It prints the Docker volume name, tool results, and model answer. Each run accepts one prompt.

Free models have request limits and availability can change. The default `openrouter/free` router can choose different models, and not every free model supports tool calling. A live request needs a valid OpenRouter key and an available tool-capable free model.

## Run tests without a key

```powershell
python -m pytest -q
```

Most tests use simulated model responses and do not make network requests. The opt-in package installation test downloads small packages. The small `AgentState` type in `graph.py` lists the information passed between those steps.

## Current flow

```text
Prompt → check → Jev → model → workspace tools → model → answer
```

The model may repeat the tool step. There is no separate tool-call limit, but the agent still stops after at most 25 model calls per prompt. Search checks text in files without caring about letter case; it does not use semantic indexing. Search reports when it skips files larger than 1 MiB. Tool results, including file contents, are sent to the selected model provider as context.

Each conversation uses a separate Docker volume and temporary container. The container is removed after the run; its named volume is retained for inspection and continuation. The original template in `../broken-repos/broken-flaskr-blog` stays unchanged. To inspect an attempt, replace `VOLUME_NAME` with the exact name printed by the agent:

```powershell
docker run --rm -it --network none --read-only -w /workspace/challenge --mount type=volume,source=VOLUME_NAME,target=/workspace/challenge,readonly --entrypoint sh coding-agent-workspace:latest
```

To delete only that attempt's volume after review, use `docker volume rm VOLUME_NAME`. Deleting a volume prevents that saved conversation from reopening its workspace. Be careful to select the intended name. Previous Phase 2 copies may still be in `.runtime/workspaces/`.

Workspace containers have outbound network access, no host project mount, and a 120-second command timeout with bounded output. A timeout stops the whole attempt. Python packages installed using `pip` go into `.agent-deps/python` in that workspace volume and are available to both the agent and terminal. npm installs use the project's usual `node_modules`; its cache is in `.agent-deps/npm-cache`. The dependency folder is hidden from the explorer and search. Reopen an existing workspace to use the updated image and network settings.

Pip is configured to replace existing target-folder packages when installing, so version changes take effect. This can upgrade a package on a repeated install. Editable installs and packages that rely on `.pth` startup files are not supported by this target-folder setup; use a project virtual environment for those cases.

Docker has memory, CPU, and process limits; volume disk usage is not limited by this prototype. Network access is not restricted to package registries: the shared Docker bridge may also reach other workspace containers and host services. Docker containers alone are not a sufficient security boundary for a public multi-user platform.

Docker integration tests are opt-in because they create disposable containers and volumes:

```powershell
$env:AGENT_DOCKER_TEST='1'
python -m pytest tests/test_docker_integration.py -q
```

To test real package downloads using temporary workspaces, set `AGENT_NETWORK_TEST=1` and run `python -m pytest tests/test_workspace_packages.py -q`.

### Context handling

The context layer is off by default. When enabled, it checks the model request before each call. Near the configured limit, it summarizes older messages, keeps approximately the most recent 30% by tokens, and preserves tool requests with their results. The checkpointer still holds the original conversation.

LangMem selects useful information from the protected summary. The summary and selected details use the current chat's namespace in LangGraph's PostgreSQL vector store. The local `sentence-transformers/all-MiniLM-L6-v2` model generates embeddings. If storage is unavailable or exceeds the configured 70% pool or 10% memory budget, the agent warns and continues with the summary; the original history remains available in the checkpoint. Memory extraction will be retried on a later turn when compaction is needed again. There is no separate durable indexing queue.

To use the feature, the configured PostgreSQL server must have the pgvector extension available, and the optional `memory` dependencies and local embedding model must be installed. The current Compose image is still `postgres:17`; it has not been migrated to a pgvector image. Example settings are in `.env.context.example`. Set the model window, output reserve and safety margin for your actual endpoint; token counts are estimates and the 10% storage budget is not a hard filesystem quota. The existing API uses a shared token and does not provide user-level authorization.
# Evaluation queue (local development)

Start RabbitMQ with `docker compose --profile queue up -d rabbitmq`, install the
project dependencies, and apply migrations with `python -m coding_agent.database.migrate`.
Run `python -m coding_agent.queue.dispatcher` and `python -m coding_agent.queue.worker`
in separate terminals alongside the API. Both use the coding-agent `.env` file.
The worker needs access to the same Docker host and workspace volumes as the API.
The default RabbitMQ credentials are for local development only; set `RABBITMQ_USER`,
`RABBITMQ_PASSWORD`, and `RABBITMQ_URL` to matching values for other environments.
New jobs have normal priority, retries have high priority, and normal jobs waiting
five minutes are promoted. The user-facing submission status remains in PostgreSQL.
