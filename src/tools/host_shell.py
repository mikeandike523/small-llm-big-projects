from __future__ import annotations

import os
import subprocess
import threading

ENABLE_REDACTION = True

from src.tools._subprocess import run_command
from src.tools._managed_process import run_command_streaming
from src.tools._autoresponse import get_applicable_rules
from src.tools._memory import validate_memory_target
from src.tools._validate_timeout import validate_timeout
from src.utils.exceptions import ToolTimeoutError, ToolHangError
from src.terminal.shell_resolver import resolve_cmd as _resolve_cmd

STREAMS_RESULT = True

MAX_TIMEOUT = 300
DEFAULT_TIMEOUT = 120
TIMEOUT_HINT = "Consider using a dedicated tool, or running a fast command on the shell"

# Seconds of stdout idle before the LLM hang-watchdog fires for the first time.
# Should be generous enough for slow operations (npm install, compilation, etc.)
# but short enough to catch genuinely stuck processes.
DEFAULT_HANG_TIMEOUT = 30

# Agent may request up to this many seconds of idle tolerance via the hang_timeout
# argument. The overall command timeout is still the hard cap on total runtime.
MAX_HANG_TIMEOUT = 120


DEFINITION = {
    "type": "function",
    "function": {
        "name": "host_shell",
        "description": (
            "Run a command in the host shell. "
            "Highly privileged — use dedicated tools when possible. "
            "Commands must be non-interactive; interactive prompts will hang indefinitely (ToolHangError). "
            "use_known_autoresponse=true (default) handles common prompts automatically. "
            "Result is returned inline (target='return_value', default) "
            "or stored in a session memory key (target='session_memory')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Command name or path to executable.",
                },
                "command_args": {
                    "type": "array",
                    "description": "List of arguments to pass to the command.",
                    "items": {"type": "string"},
                },
                "timeout": {
                    "type": "number",
                    "description": (
                        f"Command timeout in seconds. "
                        f"Default {DEFAULT_TIMEOUT}, max {MAX_TIMEOUT}."
                    ),
                    "minimum": 1,
                    "maximum": MAX_TIMEOUT,
                },
                "target": {
                    "type": "string",
                    "enum": ["return_value", "session_memory"],
                    "description": (
                        "'return_value' (default): return output inline. "
                        "'session_memory': write output to a session memory key."
                    ),
                },
                "memory_key": {
                    "type": "string",
                    "description": (
                        "Required when target is 'session_memory'; must be omitted otherwise. "
                        "The key to write the command output to."
                    ),
                },
                "use_known_autoresponse": {
                    "type": "boolean",
                    "description": (
                        "If true, automatically answer known interactive prompts "
                        "(e.g. npx install confirmations) using the built-in autoresponse "
                        "manifest. Responses are matched by command name and prompt text. "
                        "Default true."
                    ),
                },
                "hang_timeout": {
                    "type": "number",
                    "description": (
                        f"Seconds of idle output after which the process is considered hung "
                        f"(no new output and no autoresponder matched). "
                        f"Default {DEFAULT_HANG_TIMEOUT}, max {MAX_HANG_TIMEOUT}."
                    ),
                    "minimum": 1,
                    "maximum": MAX_HANG_TIMEOUT,
                },
            },
            "required": ["command", "command_args"],
            "additionalProperties": False,
        },
    },
}


def needs_approval(
    args: dict, session_data: dict | None = None, special_resources: dict | None = None
) -> bool:
    from src.tools._approval import is_full_auto

    return not is_full_auto(special_resources)


# ---------------------------------------------------------------------------
# Active shell output registry — used by the resume handler to emit a
# shell_output_snapshot when the browser reconnects during a running shell.
# ---------------------------------------------------------------------------

_active_outputs: dict[str, list[str]] = {}
_active_outputs_lock = threading.Lock()


def get_active_output(session_id: str) -> str | None:
    """Return the accumulated shell output for a currently-running shell, or None."""
    with _active_outputs_lock:
        parts = _active_outputs.get(session_id)
        return "".join(parts) if parts is not None else None


def execute(
    args: dict, session_data: dict | None = None, special_resources: dict | None = None
) -> str:
    if session_data is None:
        session_data = {}

    command = args["command"]
    command_args = args.get("command_args", [])
    timeout = args.get("timeout", DEFAULT_TIMEOUT)
    target = args.get("target", "return_value")
    memory_key = args.get("memory_key")
    use_known_autoresponse = args.get("use_known_autoresponse", True)
    hang_timeout = args.get("hang_timeout", DEFAULT_HANG_TIMEOUT)

    validate_timeout("host_shell", timeout, DEFAULT_TIMEOUT, MAX_TIMEOUT)
    validate_timeout(
        "host_shell hang_timeout", hang_timeout, DEFAULT_HANG_TIMEOUT, MAX_HANG_TIMEOUT
    )

    target_error = validate_memory_target(args)
    if target_error:
        return target_error

    sr = special_resources or {}
    on_chunk = sr.get("on_chunk")
    emit_backend_log = sr.get("emit_backend_log")
    on_sampler_usage = sr.get("on_sampler_usage")
    on_sampler_request_log = sr.get("on_sampler_request_log")
    on_sampler_reasoning_detected = sr.get("on_sampler_reasoning_detected")
    make_sampler_callbacks = sr.get("make_sampler_callbacks")
    cancel_event: threading.Event | None = sr.get("cancel_event")
    session_id: str | None = sr.get("session_id")
    session_cwd: str | None = sr.get("session_current_working_dir")
    session_llm = sr.get("llm")

    try:
        cmd = _resolve_cmd(command, command_args)
        if isinstance(cmd, str):
            return cmd  # error message from shell resolution
        if on_chunk is not None:
            autoresponses = (
                get_applicable_rules(cmd) if use_known_autoresponse else None
            )

            # Wrap on_chunk to track accumulated output for resume snapshots.
            if session_id:
                with _active_outputs_lock:
                    _active_outputs[session_id] = []

                original_on_chunk = on_chunk

                def _tracking_on_chunk(chunk: str, _sid: str = session_id) -> None:
                    with _active_outputs_lock:
                        parts = _active_outputs.get(_sid)
                        if parts is not None:
                            parts.append(chunk)
                    original_on_chunk(chunk)

                tracked_on_chunk = _tracking_on_chunk
            else:
                tracked_on_chunk = on_chunk

            try:
                result = run_command_streaming(
                    cmd,
                    timeout,
                    tracked_on_chunk,
                    autoresponses=autoresponses,
                    hang_timeout=hang_timeout,
                    emit_backend_log=emit_backend_log,
                    on_sampler_usage=on_sampler_usage,
                    on_sampler_request_log=on_sampler_request_log,
                    on_sampler_reasoning_detected=on_sampler_reasoning_detected,
                    make_sampler_callbacks=make_sampler_callbacks,
                    llm=session_llm,
                    tool_name="host_shell",
                    timeout_hint=TIMEOUT_HINT,
                    cancel_event=cancel_event,
                    cwd=session_cwd,
                )
            finally:
                if session_id:
                    with _active_outputs_lock:
                        _active_outputs.pop(session_id, None)
        else:
            result = run_command(
                cmd, timeout, cancel_event=cancel_event, cwd=session_cwd
            )
    except subprocess.TimeoutExpired:
        # Non-streaming path timeout (run_command); no partial output available.
        raise ToolTimeoutError("host_shell", timeout, hint=TIMEOUT_HINT)
    except (ToolTimeoutError, ToolHangError):
        raise

    output = str(result)

    if target == "return_value":
        return output

    if target == "session_memory":
        # This write bypasses the central execute_tool() redaction (it only
        # scans the return value, not this side effect), so redact here
        # directly. sr["request_unredacted"] is the framework-resolved bypass
        # decision (already accounts for approval + ALLOW_REQUEST_UNREDACTED).
        stored_output = output
        if not sr.get("request_unredacted"):
            from src.redaction.core import redact as _redact

            stored_output = _redact(None, stored_output)

        memory = session_data.get("memory")
        if not isinstance(memory, dict):
            memory = {}
            session_data["memory"] = memory
        memory[memory_key] = stored_output
        return f"Command output written to session memory key {memory_key!r}."

    return output
