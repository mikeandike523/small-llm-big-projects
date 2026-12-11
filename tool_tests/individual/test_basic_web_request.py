from __future__ import annotations
import json
from tool_tests.helpers import CheckList
from tool_tests.helpers.env import TestEnv
from tool_tests.helpers.http_server import MicroServer
from src.tools import execute_tool


def run(env: TestEnv, server: MicroServer | None = None):
    cl = CheckList("basic_web_request")
    try:
        if server is None:
            cl.skip("No MicroServer provided — skipping all HTTP checks")
            return cl.result()

        # GET /hello -> 200, body contains "hello world"
        r, _ = execute_tool(
            "basic_web_request",
            {
                "url": f"{server.base_url}/hello",
                "content_type": "text/plain",
                "accept": "text/plain",
                "method": "GET",
                "timeout": 10,
            },
            env.session_data,
        )
        cl.check(
            "GET /hello status",
            "Response indicates HTTP 200",
            "200" in r,
            f"got: {r!r}",
        )
        cl.check(
            "GET /hello body",
            "Response body contains 'hello world'",
            "hello world" in r,
            f"got: {r!r}",
        )

        # GET /json -> 200, JSON response with ok=true
        r2, _ = execute_tool(
            "basic_web_request",
            {
                "url": f"{server.base_url}/json",
                "content_type": "application/json",
                "accept": "application/json",
                "method": "GET",
                "timeout": 10,
            },
            env.session_data,
        )
        cl.check(
            "GET /json status",
            "Response indicates HTTP 200",
            "200" in r2,
            f"got: {r2!r}",
        )
        cl.check(
            "GET /json ok field",
            "Response contains 'true' for ok field",
            "true" in r2.lower(),
            f"got: {r2!r}",
        )

        # POST /echo with body "testbody" -> JSON response has body="testbody"
        r3, _ = execute_tool(
            "basic_web_request",
            {
                "url": f"{server.base_url}/echo",
                "content_type": "application/json",
                "accept": "application/json",
                "method": "POST",
                "timeout": 10,
                "body": "testbody",
            },
            env.session_data,
        )
        cl.check(
            "POST /echo status",
            "Response indicates HTTP 200",
            "200" in r3,
            f"got: {r3!r}",
        )
        cl.check(
            "POST /echo body echoed",
            "Response contains the echoed body text 'testbody'",
            "testbody" in r3,
            f"got: {r3!r}",
        )
        # pretty_json (default true) re-indents a JSON body for any accept type.
        json_args = {
            "url": f"{server.base_url}/json",
            "method": "GET",
            "timeout": 10,
        }
        r4, _ = execute_tool("basic_web_request", json_args, env.session_data)
        cl.check(
            "pretty_json default",
            "A JSON body fetched with accept */* is pretty-printed by default",
            '{\n  "ok": true\n}' in r4,
            f"got: {r4!r}",
        )

        r5, _ = execute_tool(
            "basic_web_request",
            {**json_args, "pretty_json": False},
            env.session_data,
        )
        cl.check(
            "pretty_json false keeps raw body",
            "pretty_json=false returns the JSON body exactly as sent",
            '{"ok": true}' in r5 and '{\n  "ok"' not in r5,
            f"got: {r5!r}",
        )

        r6, _ = execute_tool(
            "basic_web_request",
            {**json_args, "accept": "application/json", "pretty_json": False},
            env.session_data,
        )
        cl.check(
            "pretty_json false with JSON accept",
            "pretty_json=false emits compact JSON when accept is JSON",
            '{"ok": true}' in r6 and '{\n  "ok"' not in r6,
            f"got: {r6!r}",
        )

        r7, _ = execute_tool(
            "basic_web_request",
            {**json_args, "url": f"{server.base_url}/hello"},
            env.session_data,
        )
        cl.check(
            "pretty_json leaves non-JSON alone",
            "A plain-text body is returned unchanged",
            "hello world" in r7,
            f"got: {r7!r}",
        )
        # form: object -> application/x-www-form-urlencoded body
        form_args = {
            "url": f"{server.base_url}/echo",
            "method": "POST",
            "accept": "application/json",
            "timeout": 10,
        }
        r8, _ = execute_tool(
            "basic_web_request",
            {
                **form_args,
                "form": {"name": "Ada Lovelace", "tag": ["a&b", "c"], "ok": True},
            },
            env.session_data,
        )
        cl.check(
            "form encodes object",
            "form fields are URL-encoded, lists repeat the key, booleans are lowercase",
            "name=Ada+Lovelace&tag=a%26b&tag=c&ok=true" in r8,
            f"got: {r8!r}",
        )
        cl.check(
            "form sets content type",
            "form sends Content-Type application/x-www-form-urlencoded",
            "application/x-www-form-urlencoded" in r8,
            f"got: {r8!r}",
        )

        r9, _ = execute_tool(
            "basic_web_request",
            {
                **form_args,
                "content_type": "application/x-www-form-urlencoded",
                "body": {"q": "x y"},
            },
            env.session_data,
        )
        cl.check(
            "object body with form content type",
            "An object body with a form content_type is form-encoded",
            "q=x+y" in r9,
            f"got: {r9!r}",
        )

        r10, _ = execute_tool(
            "basic_web_request",
            {**form_args, "form": {"a": "1"}, "body": "raw"},
            env.session_data,
        )
        cl.check(
            "form and body rejected",
            "Passing both form and body returns an error",
            r10.startswith("Error:") and "not both" in r10,
            f"got: {r10!r}",
        )
    except Exception as e:
        cl.record_exception(e)
    return cl.result()
