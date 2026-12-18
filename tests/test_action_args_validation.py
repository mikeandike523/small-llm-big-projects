"""Flat-schema tools reject arguments the chosen action would ignore."""

from __future__ import annotations

import re

import pytest

from src.tools import dom_analyzer, execute_tool, session_memory

HTML = "<html><body><p id='a'>one</p><p>two</p></body></html>"
TOOLS = {
    "session_memory": (session_memory, set()),
    "dom_analyzer": (dom_analyzer, {"memory_key"}),
}


def _run(name: str, args: dict) -> tuple[str, dict]:
    memory = {"page": HTML, "json": '{"a": 1}'}
    result, _ = execute_tool(name, args, {"memory": memory}, {})
    return result, memory


@pytest.mark.parametrize("name", TOOLS)
def test_table_matches_schema_and_used_by_notes(name) -> None:
    module, common = TOOLS[name]
    table = module.ARGS_BY_ACTION
    props = module.DEFINITION["function"]["parameters"]["properties"]
    assert set(table) == set(props["action"]["enum"])
    assert {a for used in table.values() for a in used} == (
        set(props) - {"action"} - common
    )
    for param in set(props) - {"action"} - common:
        note = re.search(r"Used by: ([\w, ]+)\.", props[param]["description"])
        assert note, f"{param} has no 'Used by' note"
        assert set(note.group(1).split(", ")) == {
            action for action, used in table.items() if param in used
        }, param


@pytest.mark.parametrize(
    "args, unused",
    [
        ({"action": "get", "key": "page", "target": "session_memory"}, "target"),
        ({"action": "get", "key": "page", "output_key": "out"}, "output_key"),
        ({"action": "get", "key": "json", "path": "a"}, "path"),
        ({"action": "set", "key": "new", "value": "v", "text": "t"}, "text"),
        ({"action": "delete", "key": "page", "prefix": "p"}, "prefix"),
    ],
)
def test_session_memory_rejects_unused_args(args, unused) -> None:
    result, memory = _run("session_memory", args)
    assert result.startswith(f"Error: action {args['action']!r} does not use: {unused}")
    assert set(memory) == {"page", "json"}


@pytest.mark.parametrize(
    "args, unused",
    [
        ({"action": "preview", "output_key": "out"}, "output_key"),
        ({"action": "list_children", "output_key": "out"}, "output_key"),
        ({"action": "find_nodes", "selector": "p", "output_key": "o"}, "output_key"),
        ({"action": "find_nodes", "selector": "p", "path": ["html"]}, "path"),
    ],
)
def test_dom_analyzer_rejects_unused_args(args, unused) -> None:
    result, memory = _run("dom_analyzer", {"memory_key": "page", **args})
    assert result.startswith(f"Error: action {args['action']!r} does not use: {unused}")
    assert set(memory) == {"page", "json"}


def test_error_says_which_actions_accept_the_argument() -> None:
    result, _ = _run(
        "dom_analyzer", {"memory_key": "page", "action": "preview", "output_key": "o"}
    )
    assert "'output_key' is only used by: get_node, get_attribute." in result
    assert "Arguments for 'preview': memory_key, path, truncate_chars, depth." in result


def test_empty_filler_values_are_tolerated() -> None:
    result, _ = _run(
        "session_memory",
        {"action": "get", "key": "page", "output_key": "", "path_steps": []},
    )
    assert result == HTML


def test_valid_calls_still_work() -> None:
    result, memory = _run(
        "dom_analyzer",
        {
            "memory_key": "page",
            "action": "get_attribute",
            "selector": "#a",
            "attribute": "id",
            "output_key": "out",
        },
    )
    assert memory["out"] == "a", result
    result, _ = _run(
        "session_memory", {"action": "extract_json", "key": "json", "path": "a"}
    )
    assert result == "1"
