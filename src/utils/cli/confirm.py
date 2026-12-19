"""Confirmation prompt for commands whose stdout is meant to be captured."""

import sys
from contextlib import redirect_stdout

import click


def confirm_on_stderr(text: str, *, abort: bool = False) -> bool:
    """Like click.confirm, but never writes to stdout.

    click.confirm(err=True) isn't enough: it still passes the prompt's last
    character to input(), which writes it to stdout when that is redirected,
    so `cmd > file` would save a stray leading space.
    """
    with redirect_stdout(sys.stderr):
        return click.confirm(text, abort=abort, err=True)
