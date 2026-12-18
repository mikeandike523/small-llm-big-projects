"""Per-action argument checks for tools with one flat schema and an `action`.

Models handle a flat argument schema better than a union of per-action structs,
but JSON Schema then cannot say which arguments belong to which action. Each
such tool declares that in a table and checks it here at runtime.
"""

from __future__ import annotations

from typing import Collection, Mapping


def validate_action_args(
    args: dict,
    args_by_action: Mapping[str, Collection[str]],
    common_args: Collection[str] = (),
) -> str | None:
    """Reject arguments that the chosen action would silently ignore.

    args_by_action maps each action to the arguments it uses; common_args are
    accepted by every action ('action' itself always is). Empty strings and
    empty lists count as not given, since some models fill in unused optional
    arguments with them.

    Returns an error string for the model, or None when the arguments are fine.
    An unknown action returns None: reporting that is the tool's own job. Call
    this before doing any work, so a rejected call has no side effects.
    """
    action = args.get("action")
    if action not in args_by_action:
        return None

    accepted = {"action", *common_args, *args_by_action[action]}
    unused = [k for k, v in args.items() if k not in accepted and v not in ("", [])]
    if not unused:
        return None

    lines = [f"Error: action {action!r} does not use: {', '.join(unused)}."]
    for name in unused:
        users = [a for a, names in args_by_action.items() if name in names]
        if users:
            lines.append(f"'{name}' is only used by: {', '.join(users)}.")
    usable = [*common_args, *args_by_action[action]]
    lines.append(f"Arguments for {action!r}: {', '.join(usable) or '(none)'}.")
    return " ".join(lines)
