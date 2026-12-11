"""application/x-www-form-urlencoded support for the HTTP tools.

One encoder shared by every path that turns an object into a form body
(basic_web_request's `form` parameter, and an object `body` sent with a
form content type), so both produce byte-identical output.
"""

from typing import Any, Mapping
from urllib.parse import urlencode

FORM_URLENCODED_CONTENT_TYPE = "application/x-www-form-urlencoded"

# JSON-schema for one form field value: a scalar, or a list of scalars
# (sent as the same key repeated, e.g. tag=a&tag=b).
_SCALAR_SCHEMAS: list[dict] = [
    {"type": "string"},
    {"type": "number"},
    {"type": "boolean"},
    {"type": "null"},
]
FORM_FIELD_VALUE_SCHEMA: dict = {
    "anyOf": [*_SCALAR_SCHEMAS, {"type": "array", "items": {"anyOf": _SCALAR_SCHEMAS}}]
}


def is_form_urlencoded_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";")[0].strip().lower()
    return media_type == FORM_URLENCODED_CONTENT_TYPE


def _scalar_to_text(key: str, value: Any) -> str:
    # bool before int/float: bool is a subclass of int.
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (str, int, float)):
        return str(value)
    raise ValueError(
        f"form field {key!r} has a {type(value).__name__} value; form fields "
        "must be a string, number, boolean, null, or a list of those. "
        "Nested objects cannot be form-encoded -- flatten them first "
        "(e.g. 'user[name]': 'Ada') or send JSON instead."
    )


def encode_form_body(fields: Mapping[str, Any]) -> str:
    """Encode an object as an application/x-www-form-urlencoded string.

    Field order is preserved. A list value repeats the key once per item
    (`{"tag": ["a", "b"]}` -> `tag=a&tag=b`); booleans become `true`/`false`
    and null becomes an empty value. Spaces encode as `+`. Raises ValueError
    for nested objects or nested lists.
    """
    if not isinstance(fields, Mapping):
        raise ValueError(f"form data must be an object, got {type(fields).__name__}")
    pairs: list[tuple[str, str]] = []
    for key, value in fields.items():
        if not isinstance(key, str):
            raise ValueError(f"form field names must be strings, got {key!r}")
        if isinstance(value, list):
            for item in value:
                if isinstance(item, (list, dict)):
                    raise ValueError(
                        f"form field {key!r} contains a nested "
                        f"{type(item).__name__}; list items must be scalars."
                    )
                pairs.append((key, _scalar_to_text(key, item)))
        else:
            pairs.append((key, _scalar_to_text(key, value)))
    return urlencode(pairs)
