"""Command-line front end of the JSON editor engine.

A command that edits JSON captures everything after its own arguments and hands
it over unparsed:

    @click.command(context_settings={"allow_interspersed_args": False})
    @click.argument("name")
    @click.argument("edit_args", nargs=-1, type=click.UNPROCESSED)

Click can't parse these itself: it collects repeated options into separate lists,
which loses which value followed which path.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.utils.json_edit import Edit, SetEdit, UnsetEdit, parse_value
from src.utils.json_edit_errors import InvalidArgumentsError, UnknownActionError

JSON_EDIT_USAGE = """\
set -p PATH (-v VALUE | -s STRING) [-p PATH ...]
unset -p PATH [-p PATH ...]
pretty-print"""


@dataclass(frozen=True)
class EditCommand:
    edits: list[Edit]


@dataclass(frozen=True)
class PrettyPrintCommand: ...


JsonEditCommand = EditCommand | PrettyPrintCommand


def _read_flags(args: Sequence[str], allowed: tuple[str, ...]) -> list[tuple[str, str]]:
    """Split args into (flag, value) pairs, accepting both '-p x' and '-px'.

    Whatever follows a flag is its value, even if it starts with a dash, so that
    '-v -5' works.
    """
    pairs = []
    remaining = iter(args)
    for arg in remaining:
        flag, attached = arg[:2], arg[2:]
        if flag not in allowed:
            raise InvalidArgumentsError(
                f"Unexpected argument {arg!r}. Expected one of: {', '.join(allowed)}."
            )
        value = attached or next(remaining, None)
        if value is None:
            raise InvalidArgumentsError(f"{flag} needs a value.")
        pairs.append((flag, value))
    return pairs


def _parse_set(args: Sequence[str]) -> list[Edit]:
    edits: list[Edit] = []
    path = None
    for flag, value in _read_flags(args, ("-p", "-v", "-s")):
        if flag == "-p":
            if path is not None:
                raise InvalidArgumentsError(f"Path {path!r} has no -v or -s after it.")
            path = value
            continue
        if path is None:
            raise InvalidArgumentsError(f"{flag} {value!r} has no -p before it.")
        edits.append(SetEdit(path, parse_value(value) if flag == "-v" else value))
        path = None
    if path is not None:
        raise InvalidArgumentsError(f"Path {path!r} has no -v or -s after it.")
    if not edits:
        raise InvalidArgumentsError("set needs at least one -p with a -v or -s.")
    return edits


def _parse_unset(args: Sequence[str]) -> list[Edit]:
    edits: list[Edit] = [UnsetEdit(path) for _, path in _read_flags(args, ("-p",))]
    if not edits:
        raise InvalidArgumentsError("unset needs at least one -p.")
    return edits


def parse_json_edit_args(args: Sequence[str]) -> JsonEditCommand:
    """Parse an action and its flags (see JSON_EDIT_USAGE).

    Raises JsonEditArgsError, or InvalidJsonValueError for a bad -v.
    """
    action, *rest = args or [None]
    match action:
        case "set":
            return EditCommand(_parse_set(rest))
        case "unset":
            return EditCommand(_parse_unset(rest))
        case "pretty-print":
            if rest:
                raise InvalidArgumentsError("pretty-print takes no arguments.")
            return PrettyPrintCommand()
    problem = "Missing action" if action is None else f"Unknown action {action!r}"
    raise UnknownActionError(f"{problem}. Expected set, unset or pretty-print.")
