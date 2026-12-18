import json
from typing import Any

import httpx

from src.utils.http.helpers import (
    apply_service_tokens_to_headers,
    ensure_session_memory,
    format_response,
    is_json_content_type,
    load_latest_service_tokens_from_db,
    validate_string_list,
)
from src.utils.http.form_encoding import (
    FORM_FIELD_VALUE_SCHEMA,
    FORM_URLENCODED_CONTENT_TYPE,
    encode_form_body,
    is_form_urlencoded_content_type,
)
from src.tools._validate_timeout import validate_timeout
from src.tools._cancellation import check_cancelled, get_cancel_event
from src.tools._async_http import request_with_cancel
from src.tools._memory import validate_memory_target
from src.utils.exceptions import ToolTimeoutError

DEFAULT_TIMEOUT = 30
MIN_TIMEOUT = 5
MAX_TIMEOUT = 120
TIMEOUT_HINT = None

DEFINITION: dict = {
    "type": "function",
    "function": {
        "name": "basic_web_request",
        "description": (
            "Make an HTTP or HTTPS request. "
            "Supports service tokens: list them in load_service_tokens as '<provider>' or "
            "'<provider>:<name>' and reference them in header values as "
            "'service_token:<provider>' or 'service_token:<provider>:<name>'. "
            "If exactly one token is loaded and no Authorization header is provided, "
            "Bearer auth is injected automatically. "
            "For large responses use target='session_memory' to avoid inline context bloat. "
            "To submit an HTML-style form (application/x-www-form-urlencoded), "
            "pass the fields as an object in 'form'; it is encoded for you."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The url to request"},
                "content_type": {
                    "type": "string",
                    "description": (
                        "The MIME content type of the request body. "
                        "Omit for requests with no body (e.g. GET). "
                        "Required when body is an object. "
                        "Optional with 'form' (defaults to "
                        "application/x-www-form-urlencoded)."
                    ),
                },
                "accept": {
                    "type": "string",
                    "description": (
                        "The expected MIME content type of the response (default '*/*'). "
                        "Set to 'application/json' to enable JSON parsing of the response."
                    ),
                },
                "method": {
                    "type": "string",
                    "description": "The HTTP method",
                    "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"],
                },
                "headers": {
                    "type": "object",
                    "description": "Optional HTTP headers as key-value pairs",
                    "additionalProperties": {"type": "string"},
                },
                "body": {
                    "anyOf": [{"type": "string"}, {"type": "object"}],
                    "description": (
                        "Optional body data. Can be a plain string or an object. "
                        "If content_type is JSON-like (e.g. application/json), "
                        "objects are automatically serialized to JSON. "
                        "If content_type is application/x-www-form-urlencoded, "
                        "objects are form-encoded (same rules as 'form'). "
                        "Pass a raw string for exact body control. "
                        "Do not combine with 'form'."
                    ),
                },
                "form": {
                    "type": "object",
                    "description": (
                        "Form fields to send as an application/x-www-form-urlencoded "
                        'body, e.g. {"username": "ada", "remember": true}. '
                        "Values may be strings, numbers, booleans, null (empty value), "
                        "or a list of those (the key is repeated once per item: "
                        '{"tag": ["a", "b"]} -> tag=a&tag=b). '
                        "Values are URL-encoded for you -- do not pre-encode them. "
                        "Sets the Content-Type automatically. Use with POST, PUT, "
                        "PATCH or DELETE; for GET put parameters in the url's query "
                        "string instead. Do not combine with 'body'."
                    ),
                    "additionalProperties": FORM_FIELD_VALUE_SCHEMA,
                },
                "timeout": {
                    "type": "integer",
                    "description": (
                        f"The request time limit in seconds "
                        f"(minimum {MIN_TIMEOUT}, maximum {MAX_TIMEOUT}, default {DEFAULT_TIMEOUT})."
                    ),
                    "minimum": MIN_TIMEOUT,
                    "maximum": MAX_TIMEOUT,
                },
                "pretty_json": {
                    "type": "boolean",
                    "description": (
                        "Pretty-print a response body that is a valid JSON object "
                        "or array (2-space indent), whatever the accept type. "
                        "Default true. Set false to keep the body exactly as sent "
                        "(compact JSON when accept is JSON)."
                    ),
                },
                "debug_show_bad_json": {
                    "type": "boolean",
                    "description": (
                        "If the response content type is expected to be JSON, "
                        "but the response body is not valid JSON, "
                        "show the response body text instead of an error message. "
                        "If debug_show_bad_json is true, it is recommended to "
                        "set the target parameter to session_memory "
                        "so it can be read in chunks by other tools."
                    ),
                },
                "load_service_tokens": {
                    "type": "array",
                    "description": (
                        "A list of service tokens to load for this request, each "
                        "either '<provider>' (its most recently created token) or "
                        "'<provider>:<name>' (a specific named token). "
                        "Use a service token in header item values with the special "
                        "syntax service_token:<entry>, where <entry> is written exactly "
                        "as in this list, for example, "
                        "Authorization: Bearer service_token:<provider>:<name>. "
                        "If exactly one token is loaded and no Authorization header is provided, "
                        "Authorization: Bearer <token> is applied automatically."
                    ),
                    "items": {"type": "string"},
                },
                "target": {
                    "type": "string",
                    "enum": ["return_value", "session_memory"],
                    "description": (
                        "Where to send the file contents. "
                        "'return_value' (default) returns the contents directly. "
                        "'session_memory' writes the contents to a session memory key."
                    ),
                },
                "memory_key": {
                    "type": "string",
                    "description": (
                        "The memory key to write the file contents to. "
                        "Required when target is 'session_memory'; must be omitted otherwise."
                    ),
                },
            },
            "required": ["url", "method"],
            "additionalProperties": False,
        },
    },
}


def _pretty_json_text(text: str) -> str:
    """Re-indent `text` if it is a JSON object or array; else return it as-is."""
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if not isinstance(value, (dict, list)):
        return text
    return json.dumps(value, indent=2, ensure_ascii=False)


def needs_approval(
    args: dict, session_data: dict | None = None, special_resources: dict | None = None
) -> bool:
    return False


def execute(args, session_data, special_resources=None):
    cancel_event = get_cancel_event(special_resources)
    check_cancelled("basic_web_request", cancel_event)
    url: str = args["url"]
    content_type: str | None = args.get("content_type")
    accept: str = args.get("accept") or "*/*"
    method: str = args["method"]
    timeout: int = args.get("timeout", DEFAULT_TIMEOUT)

    validate_timeout(
        "basic_web_request",
        timeout,
        DEFAULT_TIMEOUT,
        MAX_TIMEOUT,
        min_timeout=MIN_TIMEOUT,
    )

    target_error = validate_memory_target(args)
    if target_error:
        return target_error

    headers: dict[str, str] = (args.get("headers") or {}).copy()
    body: str | dict | None = args.get("body")
    form: dict | None = args.get("form")

    if form is not None:
        if body is not None:
            return "Error: pass either 'form' or 'body', not both."
        if method == "GET":
            return (
                "Error: 'form' sends a request body, which GET does not use. "
                "Put the parameters in the url's query string, or use POST."
            )
        if content_type is None:
            content_type = FORM_URLENCODED_CONTENT_TYPE
        elif not is_form_urlencoded_content_type(content_type):
            return (
                f"Error: 'form' is always sent as {FORM_URLENCODED_CONTENT_TYPE}, "
                f"but content_type is {content_type!r}. Omit content_type, or "
                "use 'body' for other content types."
            )
        body = form

    if isinstance(body, dict):
        if content_type is None:
            return (
                "Error: 'body' is an object but 'content_type' was not provided. "
                "Specify a JSON or application/x-www-form-urlencoded content "
                "type, use 'form' for form fields, or pass a string body."
            )
        if is_json_content_type(content_type):
            body = json.dumps(body)
        elif is_form_urlencoded_content_type(content_type):
            try:
                body = encode_form_body(body)
            except ValueError as e:
                return f"Error: {e}"
        else:
            return (
                "Error: 'body' is an object but content_type is neither JSON-like "
                "nor application/x-www-form-urlencoded. Pass a string body or use "
                "one of those content types."
            )
    debug_show_bad_json: bool = bool(args.get("debug_show_bad_json", False))
    pretty_json: bool = bool(args.get("pretty_json", True))

    target = args.get("target", "return_value")

    try:
        load_service_tokens = validate_string_list(
            args.get("load_service_tokens"), "load_service_tokens"
        )
    except ValueError as e:
        return f"Error: {e}"

    if load_service_tokens:
        try:
            tokens, missing = load_latest_service_tokens_from_db(load_service_tokens)
        except Exception as e:
            return (
                "Error: Failed to load service tokens due to "
                f"{type(e).__name__}: {e}"
            )

        if missing:
            missing_list = ", ".join(missing)
            return (
                "Error: No service token found for: "
                f"{missing_list}. "
                "Create one with your service-token set command."
            )

        headers = apply_service_tokens_to_headers(headers, tokens)

        if len(tokens) == 1 and not any(k.lower() == "authorization" for k in headers):
            headers["Authorization"] = f"Bearer {next(iter(tokens.values()))}"

    if content_type is not None:
        headers.setdefault("Content-Type", content_type)
    headers.setdefault("Accept", accept)

    status_code: int | None = None
    resp_ct: str | None = None
    resp_text: str | None = None
    resp_json: Any | None = None
    json_error: str | None = None

    try:
        request_kwargs: dict[str, Any] = {"headers": headers}

        if body is not None:
            request_kwargs["content"] = body.encode("utf-8")

        resp = request_with_cancel(
            "basic_web_request",
            method,
            url,
            cancel_event=cancel_event,
            client_kwargs={"follow_redirects": True, "timeout": timeout},
            **request_kwargs,
        )

        status_code = resp.status_code
        resp_ct = resp.headers.get("content-type")
        resp_text = resp.content.decode("utf-8", errors="replace")
        # Straight off the wire, before any formatting or stubbing.
        if pretty_json:
            resp_text = _pretty_json_text(resp_text)

        if is_json_content_type(accept):
            try:
                resp_json = resp.json()
            except Exception as e:
                json_error = f"{type(e).__name__}: {e}"
                if not debug_show_bad_json:
                    resp_text = None

        if is_json_content_type(accept):
            result = format_response(
                status_code=status_code,
                response_content_type=resp_ct,
                accept=accept,
                json_value=resp_json,
                text_value=(
                    resp_text if (resp_json is None and debug_show_bad_json) else None
                ),
                json_error=json_error,
                json_indent=2 if pretty_json else None,
            )
        else:
            result = format_response(
                status_code=status_code,
                response_content_type=resp_ct,
                accept=accept,
                text_value=resp_text,
            )

    except httpx.TimeoutException:
        raise ToolTimeoutError("basic_web_request", timeout)
    except ToolTimeoutError:
        raise
    except Exception as e:
        result = format_response(
            status_code=None,
            response_content_type=None,
            accept=accept,
            json_error=f"Request failed: {type(e).__name__}: {e}",
        )

    if target == "return_value":
        return result

    memory_key = args["memory_key"]

    if target == "session_memory":
        if session_data is None:
            session_data = {}
        memory = ensure_session_memory(session_data)
        memory[memory_key] = result
        return f"Response data written to session memory item {memory_key}"

    return result
