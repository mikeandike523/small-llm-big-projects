"""Edit JSON text by path. Knows nothing about the CLI or where the text lives.

A path is dot-separated: 'accounts.main.type'. A segment is an index when its
parent is a list, and a key otherwise, so numeric object keys work. Keys that
contain a dot can't be addressed.
"""

import json
import math
from dataclasses import dataclass
from typing import Any

from src.utils.json_edit_errors import (
    InvalidJsonDocumentError,
    InvalidJsonValueError,
    InvalidPathError,
    NotAContainerError,
    PathNotFoundError,
)


@dataclass(frozen=True)
class SetEdit:
    path: str
    value: Any


@dataclass(frozen=True)
class UnsetEdit:
    path: str


Edit = SetEdit | UnsetEdit


def _parse_finite_float(text: str) -> float:
    number = float(text)
    if math.isinf(number):
        raise ValueError(f"number out of range: {text}")
    return number


def _reject_constant(text: str) -> None:
    raise ValueError(f"{text} is not valid JSON")


def _loads_strict(text: str) -> Any:
    """json.loads without Python's NaN/Infinity extensions, which aren't JSON."""
    return json.loads(
        text, parse_float=_parse_finite_float, parse_constant=_reject_constant
    )


def parse_value(text: str) -> Any:
    """Parse text as JSON, or return it unchanged if it isn't JSON.

    Text that starts like an object or list must parse. Otherwise '{a:1}', which
    is what Windows PowerShell makes of '{"a":1}', would be saved as a string.
    """
    try:
        return _loads_strict(text)
    except ValueError as exc:
        if text.lstrip().startswith(("{", "[")):
            raise InvalidJsonValueError(
                f"Value {text!r} is not valid JSON ({exc}). "
                "To store it as a string, use -s instead of -v."
            ) from exc
        return text


def _parse_document(text: str) -> Any:
    try:
        return _loads_strict(text)
    except ValueError as exc:
        raise InvalidJsonDocumentError(
            f"The current value is not valid JSON: {exc}"
        ) from exc


def _split_path(path: str) -> list[str]:
    segments = path.split(".")
    if not all(segments):
        raise InvalidPathError(
            f"Invalid path {path!r}: expected keys separated by single dots."
        )
    return segments


def _resolve_key(
    container: Any, segment: str, path: str, *, must_exist: bool
) -> str | int:
    """Return the key or index that segment refers to within container."""
    if isinstance(container, dict):
        if must_exist and segment not in container:
            raise PathNotFoundError(f"Path {path!r}: key {segment!r} does not exist.")
        return segment
    if isinstance(container, list):
        is_index = segment.isascii() and segment.isdecimal()
        if not is_index or int(segment) >= len(container):
            raise PathNotFoundError(
                f"Path {path!r}: {segment!r} is not an index of a list with "
                f"{len(container)} item(s)."
            )
        return int(segment)
    raise NotAContainerError(
        f"Path {path!r}: can't look up {segment!r} because its parent is not an "
        "object or list."
    )


def _apply_edit(document: Any, edit: Edit) -> None:
    *parents, last = _split_path(edit.path)
    container = document
    for segment in parents:
        container = container[
            _resolve_key(container, segment, edit.path, must_exist=True)
        ]

    if isinstance(edit, SetEdit):
        container[_resolve_key(container, last, edit.path, must_exist=False)] = (
            edit.value
        )
    else:
        del container[_resolve_key(container, last, edit.path, must_exist=True)]


def apply_edits(text: str, edits: list[Edit]) -> str:
    """Apply edits in order and return the new JSON text, in compact form.

    Set adds or overwrites the last key of its path; everything before it must
    already exist, so that a typo can't create a new branch. Raises a
    JsonEditError if any edit fails, in which case there is no partial result.
    """
    document = _parse_document(text)
    for edit in edits:
        _apply_edit(document, edit)
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"))


def pretty_print(text: str) -> str:
    return json.dumps(_parse_document(text), ensure_ascii=False, indent=2)
