import json
import argparse
from uuid import UUID, uuid4
from pathlib import Path

import psycopg

from .config import load_config
from .graph import build_graph
from .runtime.jev import check_input_safety, check_tool_safety, check_tool_output_safety, check_response_safety
from .safety.input_guardrail import check_input
from .safety.tool_guardrail import check_tool_risk
from .safety.tool_output_guardrail import check_tool_output
from .safety.response_guardrail import check_response
from .runtime.model import make_model, model_error
from .runtime.sanity import check_prompt
from .safety.privacy import protect_prompt
from .safety.pii_analyzer import analyze_user_prompt
from .tools import TOOLS, search_memory
from .container_workspace import start_workspace, stop_workspace, resume_workspace
from .memory import open_memory, get_workspace, save_workspace, ensure_original_chat
from .runtime.tracing import run_graph
from .agent import prepare_checkpoint


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one agent prompt with saved conversation memory.")
    parser.add_argument("--thread-id", help="Resume an existing conversation ID")
    args = parser.parse_args(argv)
    try:
        thread_id = str(UUID(args.thread_id)) if args.thread_id else str(uuid4())
    except ValueError:
        print("Invalid conversation ID.")
        return 1
    # Read one prompt and display the model's answer or tool requests.
    try:
        prompt = check_prompt(input("Your prompt: "))
        prompt, masked_count = protect_prompt(prompt, detector=analyze_user_prompt)
        if masked_count:
            print("Sensitive information was replaced before sending to the agent.")
        config = load_config()
        if not config.checkpoint_database_url:
            raise ValueError("Set CHECKPOINT_DATABASE_URL in .env before starting the agent.")
    except (ValueError, RuntimeError, EOFError, KeyboardInterrupt) as error:
        print(str(error) or "Cancelled.")
        return 1

    cleanup_failed = False
    try:
        agent_dir = Path(__file__).resolve().parents[2]
        template = agent_dir.parent / "broken-repos" / "broken-flaskr-blog"
        with open_memory(config.checkpoint_database_url, thread_id) as memory:
            volume = get_workspace(memory, thread_id)
            if args.thread_id and volume is None:
                print("Conversation ID was not found. Start a new conversation without --thread-id.")
                return 1
            workspace = None
            try:
                workspace = resume_workspace(volume) if volume else start_workspace(template)
                print(f"Conversation ID: {thread_id}")
                print(f"Workspace: {getattr(workspace, 'volume', workspace)}")
                if volume is None:
                    save_workspace(memory, thread_id, str(getattr(workspace, "volume", workspace)))
                memory_search = None
                prepare_model_context = None
                agent_tools = TOOLS
                if getattr(config, 'context_memory_enabled', False):
                    from .context.runtime import create_context_handler, create_memory_search
                    ensure_original_chat(memory, thread_id)
                    memory_search = create_memory_search(memory.conn, thread_id, config)
                    agent_tools = TOOLS + [search_memory]
                    prepare_model_context = create_context_handler(config, memory.conn, thread_id, agent_tools, warn=print)
                model = make_model(config, agent_tools)
                safety = (lambda text: check_input_safety(text, config.jev_api_key)) if config.jev_api_key else None
                tool_safety = (lambda text: check_tool_safety(text, config.jev_api_key)) if config.jev_api_key else None
                output_safety = (lambda text: check_tool_output_safety(text, config.jev_api_key)) if config.jev_api_key else None
                response_safety = (lambda text: check_response_safety(text, config.jev_api_key)) if config.jev_api_key else None
                graph = build_graph(model, workspace=workspace, checkpointer=memory,
                                    input_checker=lambda text: check_input(text, safety),
                                    tool_checker=lambda call, prompt: check_tool_risk(call, prompt, tool_safety, scan_pii=False),
                                    output_checker=lambda name, text: check_tool_output(name, text, output_safety, scan_pii=False),
                                    response_checker=lambda text, calls: check_response(text, calls, response_safety, scan_pii=False),
                                    memory_search=memory_search, prepare_model_context=prepare_model_context)
                graph_config = {"configurable": {"thread_id": thread_id}}
                prepare_checkpoint(graph, graph_config, workspace)
                result = run_graph(graph, prompt, config, thread_id=thread_id)
            finally:
                if workspace is not None:
                    try:
                        stop_workspace(workspace)
                    except RuntimeError as error:
                        print(str(error))
                        cleanup_failed = True
    except KeyboardInterrupt:
        print("Cancelled.")
        return 1
    except psycopg.Error:
        print("Could not access the checkpoint database. Check that Docker Compose PostgreSQL is running.")
        return 1
    except (ValueError, RuntimeError, OSError) as error:
        print("Could not start the conversation or workspace. Check Docker, PostgreSQL, and the conversation ID.")
        return 1
    except Exception as error:
        print(model_error(error))
        return 1
    
    if result:
        print(f"{result}\n\n")
    guardrail = result.get("input_guardrail", {})
    if guardrail.get("risk_score") is not None:
        print(f"Input safety risk score: {guardrail['risk_score']:.2f} / 1")
    elif guardrail.get("jev_status"):
        print(f"Input safety check: {guardrail['jev_status']}.")
    for call in result.get("tool_calls", []):
        print(f"Tool: {call['name']} ({call['status']})")
        print(f"Arguments: {json.dumps(call['args'], ensure_ascii=False)}")
        if call.get("result"):
            print(call["result"])
    if result.get("error"):
        print(result["error"])
        return 1
    if result.get("answer"):
        print(result["answer"])
    tests = [call for call in result.get("tool_calls", []) if call.get("name") == "run_tests"]
    if tests:
        latest = tests[-1]
        code = latest.get("exit_code")
        status = "PASSED" if code == 0 else "FAILED" if code is not None else "NOT COMPLETED"
        print(f"Recorded test result: {status} (exit code {code})")
    else:
        print("Recorded test result: run_tests was not used.")
    if not result.get("answer") and not result.get("tool_calls"):
        print("The model returned no answer or tool requests.")
    return 1 if cleanup_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
