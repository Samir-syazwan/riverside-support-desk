import os
from langfuse import get_client, propagate_attributes
from langfuse.langchain import CallbackHandler
from dotenv import load_dotenv

load_dotenv()

TRACE_IDS: dict[str, list[str]] = {}   # ticket id -> trace id of each run

def tracing_on():
    """
    Tracing on = True when Langfuse key are set in the env.
    """
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))

def stream_traced(graph, graph_input, config: dict, session_id: str,
                  user_id: str | None = None, trace_name: str = "support-ticket"):
    """Like graph.stream, but traced when Langfuse keys are set."""
    if not tracing_on():
        yield from graph.stream(graph_input, config=config, stream_mode="updates")
        return
    handler = CallbackHandler()
    config = {**config, "callbacks": [handler]} # copy, don't change the caller's dict
    with propagate_attributes(trace_name=trace_name, session_id=session_id, user_id=user_id):
        yield from graph.stream(graph_input, config=config, stream_mode="updates")
    if handler.last_trace_id: # remember this run's trace so the app can link to it
        TRACE_IDS.setdefault(session_id, []).append(handler.last_trace_id)

def run_traced(run, config: dict, session_id: str, user_id: str | None = None, trace_name: str = "support-ticket"):
    """Call run(config) and return its result; traced when Langfuse keys are set (used with harness.run)."""
    if not tracing_on():
        return run(config)
    handler = CallbackHandler()
    config = {**config, "callbacks": [handler]}
    with propagate_attributes(trace_name=trace_name, session_id=session_id, user_id=user_id):
        result = run(config)
    if handler.last_trace_id:
        TRACE_IDS.setdefault(session_id, []).append(handler.last_trace_id)
    return result

def flush():
    """
    To send any traces that is still pending
    """
    if tracing_on():
        get_client().flush()