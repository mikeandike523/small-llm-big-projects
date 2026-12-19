"""`slbp service-token echo`: stdout carries the value only (no database)."""

import subprocess
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from src.cli_routes import service_token as service_token_cli


@pytest.fixture
def run(monkeypatch):
    rows = {"github": [("", "plain"), ("work", "a\nb é")], "slack": [("bot", "x")]}
    found = []
    cursor = SimpleNamespace(
        execute=lambda sql, params: found.append(rows.get(params[0], [])),
        fetchall=lambda: found[-1],
    )
    conn = SimpleNamespace(cursor=lambda: nullcontext(cursor))
    pool = SimpleNamespace(get_connection=lambda: nullcontext(conn))
    monkeypatch.setattr(service_token_cli, "get_pool", lambda: pool)
    return lambda *args, stdin="": CliRunner().invoke(
        service_token_cli.service_token, ["echo", *args], input=stdin
    )


@pytest.mark.parametrize("flag", ["-y", "--yes"])
def test_yes_skips_prompt(run, flag):
    result = run(flag, "github", "work")
    assert result.exit_code == 0
    assert result.stdout_bytes == "a\nb é\n".encode()
    assert result.stderr == ""


def test_prompt_goes_to_stderr(run):
    result = run("github", stdin="y\n")
    assert result.exit_code == 0
    assert result.stdout == "plain\n"
    assert "Echo secure data?" in result.stderr


@pytest.mark.parametrize("stdin", ["n\n", "\n", ""])
def test_not_confirmed_prints_nothing(run, stdin):
    result = run("github", stdin=stdin)
    assert result.exit_code == 1
    assert result.stdout == ""


@pytest.mark.parametrize("args", [("nope",), ("github", "nope"), ("slack",)])
def test_missing_token_is_an_error(run, args):
    result = run("-y", *args)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "not found" in result.stderr


def test_confirm_leaves_redirected_stdout_clean():
    # A real process: CliRunner replaces input(), which is what leaks.
    code = (
        "from src.utils.cli.confirm import confirm_on_stderr\n"
        "print(confirm_on_stderr('Sure?'))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], input="y\n", capture_output=True, text=True
    )
    assert result.stdout == "True\n", result.stderr
    assert "Sure?" in result.stderr
