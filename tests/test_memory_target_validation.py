"""`target` and its memory key argument must agree in every built-in tool.

Regression: scrape_web_page called with memory_key but no target silently
ignored the key and returned the whole page inline (then stubbed it).
"""

from __future__ import annotations

import json

import pytest

from src.tools import _TOOL_MAP, execute_tool

# Minimal otherwise-valid args per tool, and the name of its key argument.
# Nothing here reaches the network or a shell: the check runs first.
CASES: dict[str, tuple[dict, str]] = {
    "basic_web_request": (
        {"url": "http://127.0.0.1:9/", "method": "POST"},
        "memory_key",
    ),
    "brave_web_search": ({"q": "x"}, "memory_key"),
    "get_environment_info": ({}, "memory_key"),
    "get_pwd": ({}, "memory_key"),
    "host_shell": ({"command": "echo", "command_args": ["x"]}, "memory_key"),
    "list_dir": ({"path": "."}, "memory_key"),
    "scrape_web_page": ({"url": "http://127.0.0.1:9/"}, "memory_key"),
    "session_memory": (
        {"action": "extract_json", "key": "src", "path": "a"},
        "output_key",
    ),
    "wikipedia": ({"url_or_title": "x"}, "memory_key"),
}


def _run(name: str, extra: dict) -> tuple[str, dict]:
    memory = {"src": json.dumps({"a": "value"})}
    session_data = {"memory": memory}
    result, _ = execute_tool(
        name,
        {**CASES[name][0], **extra},
        session_data,
        {"session_current_working_dir": "."},
    )
    return result, memory


def test_every_tool_with_a_memory_target_is_covered() -> None:
    with_target = {
        name
        for name, module in _TOOL_MAP.items()
        if "session_memory"
        in module.DEFINITION["function"]["parameters"]
        .get("properties", {})
        .get("target", {})
        .get("enum", [])
    }
    assert with_target == set(CASES)


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("target", [{}, {"target": "return_value"}])
def test_key_without_session_memory_target_is_rejected(name, target) -> None:
    key_param = CASES[name][1]
    result, memory = _run(name, {**target, key_param: "dest"})
    assert result.startswith(f"Error: '{key_param}' was provided but target")
    assert set(memory) == {"src"}


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("empty_key", [False, True])
def test_session_memory_target_without_key_is_rejected(name, empty_key) -> None:
    key_param = CASES[name][1]
    extra = {"target": "session_memory"}
    if empty_key:
        extra[key_param] = ""
    result, memory = _run(name, extra)
    assert result.startswith(f"Error: '{key_param}' is required")
    assert set(memory) == {"src"}


@pytest.mark.parametrize(
    "name", ["get_environment_info", "get_pwd", "list_dir", "session_memory"]
)
def test_matching_arguments_still_work(name) -> None:
    key_param = CASES[name][1]

    inline, memory = _run(name, {})
    assert not inline.startswith(("Error", "Failed"))
    assert set(memory) == {"src"}

    stored, memory = _run(name, {"target": "session_memory", key_param: "dest"})
    assert "'dest'" in stored
    assert memory["dest"] == inline
