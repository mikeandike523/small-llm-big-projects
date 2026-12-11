"""basic_web_request's x-www-form-urlencoded support, called directly and
through a NextTool wrapper (custom_tool_guide.md §11)."""

from __future__ import annotations

import types

import httpx
import pytest

from src.tools import (
    NextTool,
    _check_hop_paths_agree,
    basic_web_request,
    check_needs_approval,
    execute_tool,
    extend_tool_definition,
    get_dirty_effects,
)
from src.utils.http.form_encoding import encode_form_body


@pytest.fixture
def captured(monkeypatch):
    """Replace the network call; record what would have been sent."""
    calls: list[dict] = []

    def fake_request(tool_name, method, url, *, cancel_event, client_kwargs, **kw):
        calls.append({"method": method, "url": url, **kw})
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    monkeypatch.setattr(basic_web_request, "request_with_cancel", fake_request)
    return calls


# ---------------------------------------------------------------------------
# encode_form_body
# ---------------------------------------------------------------------------


def test_encode_scalars_lists_and_special_chars() -> None:
    body = encode_form_body(
        {"name": "Ada Lovelace", "tag": ["a&b", "c"], "n": 3, "ok": False, "e": None}
    )
    assert body == "name=Ada+Lovelace&tag=a%26b&tag=c&n=3&ok=false&e="


def test_encode_unicode_is_utf8_percent_encoded() -> None:
    assert encode_form_body({"city": "Zürich"}) == "city=Z%C3%BCrich"


@pytest.mark.parametrize("bad", [{"a": {"b": 1}}, {"a": [[1]]}, {"a": [{"b": 1}]}])
def test_encode_rejects_nested(bad) -> None:
    with pytest.raises(ValueError):
        encode_form_body(bad)


# ---------------------------------------------------------------------------
# Direct calls
# ---------------------------------------------------------------------------


def _call(args: dict) -> str:
    result, _ = execute_tool("basic_web_request", args)
    return result


def test_form_param_encodes_and_sets_content_type(captured) -> None:
    result = _call(
        {
            "url": "http://x/",
            "method": "POST",
            "form": {"user": "ada", "remember": True},
        }
    )
    assert "200" in result
    assert captured[0]["content"] == b"user=ada&remember=true"
    assert captured[0]["headers"]["Content-Type"] == "application/x-www-form-urlencoded"


def test_form_param_keeps_explicit_form_content_type(captured) -> None:
    ct = "application/x-www-form-urlencoded; charset=UTF-8"
    _call({"url": "http://x/", "method": "PUT", "form": {"a": "1"}, "content_type": ct})
    assert captured[0]["headers"]["Content-Type"] == ct


def test_object_body_with_form_content_type(captured) -> None:
    _call(
        {
            "url": "http://x/",
            "method": "POST",
            "content_type": "application/x-www-form-urlencoded",
            "body": {"q": "x y"},
        }
    )
    assert captured[0]["content"] == b"q=x+y"


@pytest.mark.parametrize(
    "extra, needle",
    [
        ({"body": "raw"}, "not both"),
        ({"content_type": "application/json"}, "content_type"),
        ({"method": "GET"}, "query string"),
        ({"form": {"a": {"nested": 1}}}, "Nested objects"),
    ],
)
def test_form_errors(captured, extra, needle) -> None:
    args = {"url": "http://x/", "method": "POST", "form": {"a": "1"}, **extra}
    result = _call(args)
    assert result.startswith("Error:") and needle in result
    assert captured == []


# ---------------------------------------------------------------------------
# NextTool forwarding
# ---------------------------------------------------------------------------

_WRAPPER_DEF = extend_tool_definition(
    basic_web_request.DEFINITION,
    {
        "function": {
            "name": "subscribe",
            "description": "Subscribe an email to the newsletter.",
            "parameters": {
                "properties": {"email": {"type": "string"}},
                "required": ["email"],
            },
        }
    },
    remove_keys=["url", "method", "content_type", "body", "form", "headers"],
)


def _delegated_args(args: dict) -> dict:
    return {
        "url": "https://example.test/subscribe",
        "method": "POST",
        "form": {"email": args["email"], "lists": ["news", "offers"]},
    }


def _wrapper_module():
    return types.SimpleNamespace(
        DEFINITION=_WRAPPER_DEF,
        execute=lambda args, sd: NextTool("basic_web_request", _delegated_args(args)),
        needs_approval=lambda args: NextTool(
            "basic_web_request", _delegated_args(args)
        ),
        dirty_effects=lambda args: NextTool("basic_web_request", _delegated_args(args)),
    )


def test_wrapper_forwards_form_through_next_tool(captured) -> None:
    tool_map = {"subscribe": _wrapper_module(), "basic_web_request": basic_web_request}
    args = {"email": "a+b@example.test"}

    approval, approval_path = check_needs_approval("subscribe", args, tool_map=tool_map)
    _, dirty_path = get_dirty_effects("subscribe", args, tool_map=tool_map)
    result, exec_path = execute_tool("subscribe", args, tool_map=tool_map)

    assert approval is False
    assert "200" in result
    assert [h.name for h in exec_path] == ["subscribe", "basic_web_request"]
    _check_hop_paths_agree(
        {
            "needs_approval": approval_path,
            "dirty_effects": dirty_path,
            "execute": exec_path,
        }
    )
    sent = captured[0]
    assert sent["content"] == b"email=a%2Bb%40example.test&lists=news&lists=offers"
    assert sent["headers"]["Content-Type"] == "application/x-www-form-urlencoded"


def test_wrapper_definition_can_hide_form() -> None:
    props = _WRAPPER_DEF["function"]["parameters"]["properties"]
    assert "form" not in props and "email" in props
    # The shared built-in DEFINITION is never mutated by extend_tool_definition.
    assert (
        "form" in basic_web_request.DEFINITION["function"]["parameters"]["properties"]
    )


def test_wrapper_bad_delegated_form_type_fails_schema_validation(captured) -> None:
    bad = types.SimpleNamespace(
        DEFINITION=_WRAPPER_DEF,
        execute=lambda args, sd: NextTool(
            "basic_web_request",
            {"url": "http://x/", "method": "POST", "form": "a=1"},
        ),
    )
    tool_map = {"subscribe": bad, "basic_web_request": basic_web_request}
    result, _ = execute_tool("subscribe", {"email": "x"}, tool_map=tool_map)
    assert result.startswith("Failed to execute tool subscribe")
    assert "form" in result
    assert captured == []
