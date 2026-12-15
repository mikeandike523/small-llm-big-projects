import json
import re
from typing import Any

from src.data import get_pool
from src.utils.service_tokens import resolve_service_token


def is_json_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False

    media_type = content_type.split(";")[0].strip().lower()
    return media_type == "application/json" or media_type.endswith("+json")


def format_response(
    *,
    status_code: int | None,
    response_content_type: str | None,
    accept: str,
    json_value: Any | None = None,
    text_value: str | None = None,
    json_error: str | None = None,
    json_indent: int | None = 2,
) -> str:
    ct_line = response_content_type if response_content_type else "(not set)"
    lines: list[str] = []

    lines.append(
        f"Response Status: {status_code if status_code is not None else '(no response)'}"
    )
    lines.append("")
    lines.append(f"Response Content Type: {ct_line}")
    lines.append("")

    if is_json_content_type(accept):
        lines.append("Response JSON:")
        if json_value is not None:
            lines.append(json.dumps(json_value, indent=json_indent, ensure_ascii=False))
        else:
            err = json_error or "Invalid JSON in response body"
            lines.append(json.dumps({"error": err}, indent=2, ensure_ascii=False))

        if text_value is not None:
            lines.append("")
            lines.append("Response text:")
            lines.append(text_value)
    else:
        lines.append("Response text:")
        lines.append(text_value or "")

    return "\n".join(lines)


def validate_string_list(value: Any, field_name: str) -> list[str] | None:
    """Validate that value is either None or a list[str]."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ValueError(f"'{field_name}' must be an array of strings.")
    return value


def load_latest_service_tokens_from_db(
    slugs: list[str],
) -> tuple[dict[str, str], list[str]]:
    """
    Load the token for each '<provider>' or '<provider>:<name>' slug.

    See resolve_service_token for how a slug is matched to a token.

    Returns:
      (tokens_by_slug, missing_slugs)

    Tokens are keyed by the slug as requested, not by the provider it resolved
    to, so that two names under one provider stay distinct and header
    references can be matched back to the text the caller wrote.

    Missing slugs means the queries succeeded, but no token matched.
    """
    slugs_unique = list(dict.fromkeys([s.strip() for s in slugs if s and s.strip()]))
    if not slugs_unique:
        return {}, []

    tokens: dict[str, str] = {}
    missing: list[str] = []

    with get_pool().get_connection() as conn:
        with conn.cursor() as cur:
            for slug in slugs_unique:
                value = resolve_service_token(cur, slug)
                if value is None:
                    missing.append(slug)
                else:
                    tokens[slug] = value

    return tokens, missing


def apply_service_tokens_to_headers(
    headers: dict[str, str],
    tokens: dict[str, str],
) -> dict[str, str]:
    """Replace occurrences of 'service_token:<slug>' inside header values.

    Only slugs present in tokens are replaced. One slug can be a prefix of
    another ('slack' and 'slack:bot'), so the longest is matched first;
    otherwise 'service_token:slack:bot' could become '<slack token>:bot'.
    Everything is replaced in a single pass so that text inside an already
    substituted token value is never treated as another reference.
    """
    if not tokens:
        return headers.copy()

    slugs = sorted(tokens, key=len, reverse=True)
    pattern = re.compile(f"service_token:({'|'.join(map(re.escape, slugs))})")

    return {
        key: (
            pattern.sub(lambda m: tokens[m.group(1)], value)
            if isinstance(value, str)
            else value
        )
        for key, value in headers.items()
    }


def ensure_session_memory(session_data: dict) -> dict:
    memory = session_data.get("memory")
    if not isinstance(memory, dict):
        memory = {}
        session_data["memory"] = memory
    return memory
