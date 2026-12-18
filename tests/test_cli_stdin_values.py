"""Piped CLI values and the commands that accept them (no database)."""

from contextlib import nullcontext
from types import SimpleNamespace

import click
import pytest
from click.testing import CliRunner

from src.cli_routes import skill_param as skill_param_cli
from src.cli_routes.token import set as token_set_cli
from src.utils.cli import stdin as stdin_helper
from src.utils.skill_params import parse_skill_param_path


@pytest.fixture(autouse=True)
def piped(monkeypatch):
    monkeypatch.setattr(stdin_helper, "_LAUNCHER_FLAG", "0")


@click.command()
@click.argument("value", required=False, callback=stdin_helper.value_or_stdin)
@click.pass_context
def echo_cmd(ctx, value):
    click.echo(repr((value, stdin_helper.value_came_from_stdin(ctx))))


@pytest.mark.parametrize(
    "args, stdin, expected",
    [
        (["arg"], b"piped\n", ("arg", False)),
        ([""], b"piped\n", ("", False)),  # an explicit empty value is allowed
        ([], b"piped\n", ("piped", True)),
        ([], b"piped\r\n", ("piped", True)),
        ([], b"no newline", ("no newline", True)),
        ([], b"a\r\nb\n\n", ("a\r\nb\n", True)),  # only one newline is dropped
        ([], '{"é": 1}\n'.encode(), ('{"é": 1}', True)),
        ([], b"\xef\xbb\xbfbom", ("bom", True)),
    ],
)
def test_value_or_stdin(args, stdin, expected):
    result = CliRunner().invoke(echo_cmd, args, input=stdin)
    assert result.output.strip() == repr(expected)


@pytest.mark.parametrize("stdin", [b"", b"\n", b"\xff\xfe"])
def test_unusable_stdin_is_an_error(stdin):
    assert CliRunner().invoke(echo_cmd, [], input=stdin).exit_code == 2


def test_terminal_reports_missing_value_without_reading(monkeypatch):
    monkeypatch.setattr(stdin_helper, "_LAUNCHER_FLAG", "1")
    result = CliRunner().invoke(echo_cmd, [], input=b"must not be read")
    assert result.exit_code == 2
    assert "Missing argument" in result.output


@pytest.mark.parametrize(
    "path, expected",
    [("s.key", ("s", "key")), ("s.api.region", ("s", "api.region"))],
)
def test_parse_skill_param_path(path, expected):
    assert parse_skill_param_path(path) == expected


@pytest.mark.parametrize("path", ["", "s", "s.", ".key", "s.a b", "s." + "x" * 256])
def test_parse_skill_param_path_rejects(path):
    with pytest.raises(ValueError):
        parse_skill_param_path(path)


def test_skill_param_set_from_pipe(monkeypatch):
    saved = []
    monkeypatch.setattr(skill_param_cli, "set_skill_param", lambda *a: saved.append(a))
    result = CliRunner().invoke(
        skill_param_cli.skill_param, ["set", "s.accounts"], input=b'["a", "b"]\n'
    )
    assert result.exit_code == 0, result.output
    assert saved == [("s", "accounts", '["a", "b"]')]


def test_skill_param_get_prints_raw_value_or_fails(monkeypatch):
    values = {("s", "key"): "a\nb"}
    monkeypatch.setattr(skill_param_cli, "get_skill_param", lambda *a: values.get(a))
    found = CliRunner().invoke(skill_param_cli.skill_param, ["get", "s.key"])
    assert found.stdout_bytes == b"a\nb\n"
    missing = CliRunner().invoke(skill_param_cli.skill_param, ["get", "s.nope"])
    assert missing.exit_code == 1
    assert missing.stdout == ""


@pytest.mark.parametrize(
    "args, stdin, rotated",
    [
        (["openai"], b"new\n", True),  # piping implies --yes
        (["-y", "openai", "new"], b"", True),
        (["openai", "new"], b"n\n", False),
        (["openai", "new"], b"y\n", True),
    ],
)
def test_token_set_rotation_confirmation(monkeypatch, args, stdin, rotated):
    updates = []

    def execute(sql, params):
        if sql.lstrip().startswith("UPDATE"):
            updates.append(params)

    cursor = SimpleNamespace(execute=execute, fetchone=lambda: (7, None, "old"))
    conn = SimpleNamespace(cursor=lambda: nullcontext(cursor), commit=lambda: None)
    pool = SimpleNamespace(get_connection=lambda: nullcontext(conn))
    monkeypatch.setattr(token_set_cli, "get_pool", lambda: pool)

    result = CliRunner().invoke(token_set_cli.sub_cmd_set, args, input=stdin)
    assert result.exit_code == 0, result.output
    assert updates == ([("new", 7)] if rotated else [])
