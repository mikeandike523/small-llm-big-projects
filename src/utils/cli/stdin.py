"""Let CLI commands take a value from a pipe instead of an argument.

Usage, on a command's last positional argument:

    @click.argument("value", required=False, callback=value_or_stdin)

Only commands that opt in this way ever read stdin; reading it for every
command could block ones started by another program that holds stdin open.
"""

import os
import sys

import click

# Set by the `slbp` launcher. Bash recognizes Git Bash terminals that Python's
# isatty() can mistake for a pipe. Popped, not read, so child processes (the
# server, agent shells) don't inherit an answer about somebody else's stdin.
_LAUNCHER_FLAG = os.environ.pop("SLBP_STDIN_IS_TTY", None)

_FROM_STDIN_KEY = f"{__name__}.value_from_stdin"


def stdin_is_piped() -> bool:
    """Return True if stdin is a pipe or file rather than a terminal."""
    if _LAUNCHER_FLAG is not None:
        return _LAUNCHER_FLAG == "0"
    # main.py was run directly, without the launcher.
    return sys.stdin is not None and not sys.stdin.isatty()


def value_or_stdin(
    ctx: click.Context, param: click.Parameter, value: str | None
) -> str:
    """Click callback: return the argument if given, otherwise the piped value.

    Waits for the pipe to close. One trailing newline is dropped, since most
    programs add one; everything else is kept as is. An empty pipe is an error
    so that a failed upstream command can't blank a stored value. An explicit
    "" argument is still accepted.
    """
    if value is not None:
        return value
    if not stdin_is_piped():
        raise click.MissingParameter(ctx=ctx, param=param)

    try:
        # Bytes, because Python on Windows may decode stdin with a legacy
        # codepage. utf-8-sig also drops the BOM some Windows programs prepend.
        text = sys.stdin.buffer.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise click.BadParameter(
            "stdin is not valid UTF-8.", ctx=ctx, param=param
        ) from exc

    if text.endswith("\n"):
        text = text[:-1].removesuffix("\r")
    if not text:
        raise click.BadParameter("stdin was empty.", ctx=ctx, param=param)

    ctx.meta[_FROM_STDIN_KEY] = True
    return text


def value_came_from_stdin(ctx: click.Context) -> bool:
    """Return True if value_or_stdin read this command's value from stdin.

    Stdin is used up at that point, so the command can't prompt the user.
    """
    return ctx.meta.get(_FROM_STDIN_KEY, False)
