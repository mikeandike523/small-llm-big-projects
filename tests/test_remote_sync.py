"""remote-sync-* scripts: selection, quoting, value transport and failures (no SSH)."""

import json
import shlex
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from scripts import demo_server
from scripts import remote_sync_service_tokens as tokens_script
from scripts import remote_sync_skill_params as params_script
from src.cli_routes import service_token as service_token_cli
from src.cli_routes import skill_param as skill_param_cli
from src.utils.cli import stdin as stdin_helper

CONFIG = {
    "remote_slbp": {"enter": ["multipass", "exec", "vm", "--"], "repo_dir": "/r d"}
}

LOCAL_TOKENS = {  # provider -> [(name, value)], oldest first
    "alpaca": [("live", "L"), ("", "unnamed"), ("paper", "P")],
    "alpaca.keys": [("k", "a\nb é")],
}
LOCAL_PARAMS = {"trading": [("accounts", '{"a": 1}'), ("api.region", "")]}


@pytest.fixture
def local(monkeypatch):
    """Fake local slbp, answering the commands the scripts run."""

    def fake(args):
        match args:
            case ["service-token", "list", "--json", "--provider", p]:
                rows = [{"provider": p, "name": n} for n, _ in LOCAL_TOKENS.get(p, [])]
                return json.dumps(rows)
            case ["service-token", "echo", "-y", "--", p, n]:
                return dict(LOCAL_TOKENS[p])[n]
            case ["skill-param", "list", "--json", "--", s]:
                rows = [
                    {"skill_name": s, "name": n} for n, _ in LOCAL_PARAMS.get(s, [])
                ]
                return json.dumps(rows)
            case ["skill-param", "get", "--", path]:
                skill, _, name = path.partition(".")
                return dict(LOCAL_PARAMS[skill])[name]
        raise AssertionError(args)

    monkeypatch.setattr(tokens_script, "local_slbp", fake)
    monkeypatch.setattr(params_script, "local_slbp", fake)


def labels(items):
    return [item.label for item in items]


def test_token_selection_order_and_merging(local):
    args = tokens_script.parse_args(
        ["-p", "alpaca", "-n", "paper", "-n", "", "-p", "alpaca.keys", "-a"]
    )
    items = tokens_script.collect(args.selections)
    # Local creation order, not the order given.
    assert labels(items) == ["alpaca / (no name)", "alpaca / paper", "alpaca.keys / k"]
    assert items[2].set_args == ["service-token", "set", "-n", "k", "--", "alpaca.keys"]
    assert items[2].value == "a\nb é"

    args = tokens_script.parse_args(
        ["-p", "alpaca", "-n", "paper", "-p", "alpaca", "-a"]
    )
    assert len(tokens_script.collect(args.selections)) == 3


@pytest.mark.parametrize(
    "argv",
    [[], ["-a"], ["-n", "x"], ["-p", "alpaca"], ["-p", "alpaca", "-a", "-p", "b"]],
)
def test_token_selection_usage_errors(argv):
    with pytest.raises(SystemExit) as exc:
        tokens_script.parse_args(argv)
    assert exc.value.code == 2


@pytest.mark.parametrize("argv", [["-p", "nope", "-a"], ["-p", "alpaca", "-n", "nope"]])
def test_missing_local_tokens_stop_before_syncing(local, argv):
    with pytest.raises(SystemExit) as exc:
        tokens_script.collect(tokens_script.parse_args(argv).selections)
    assert "nope" in str(exc.value.code)


def test_skill_params_collect(local):
    items = params_script.collect(["trading", "trading"])
    assert labels(items) == ["trading.accounts", "trading.api.region"]
    assert items[1].set_args == ["skill-param", "set", "--", "trading.api.region"]
    with pytest.raises(SystemExit):
        params_script.collect(["nope"])


def test_remote_command_quoting():
    args = ["service-token", "set", "-n", "it's; rm", "--", "-p $x"]
    outer = shlex.split(demo_server.remote_slbp_command(CONFIG, args))
    assert outer[:6] == ["multipass", "exec", "vm", "--", "bash", "-lc"]
    assert shlex.split(outer[6]) == ["cd", "/r d", "&&", "./slbp", *args]


@pytest.mark.parametrize("value", ["plain", "a\nb é\n", "\n", " x ", ""])
def test_values_arrive_unchanged(monkeypatch, value):
    """Through stdin, the real `set` command stores exactly the local value."""
    monkeypatch.setattr(stdin_helper, "_LAUNCHER_FLAG", "0")
    saved = []
    cursor = SimpleNamespace(execute=lambda sql, params: saved.append(params[2]))
    conn = SimpleNamespace(cursor=lambda: nullcontext(cursor), commit=lambda: None)
    pool = SimpleNamespace(get_connection=lambda: nullcontext(conn))
    monkeypatch.setattr(service_token_cli, "get_pool", lambda: pool)

    item = demo_server.RemoteSet(
        "x", ["service-token", "set", "-n", "n", "--", "p"], value
    )
    args, data = demo_server._value_transport(item)
    result = CliRunner().invoke(service_token_cli.cli, args, input=data)
    assert result.exit_code == 0, result.output
    assert saved == [value]


def test_local_slbp_drops_one_newline(monkeypatch):
    run = lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"a\n\n", stderr=b"")
    monkeypatch.setattr(demo_server.subprocess, "run", run)
    assert demo_server.local_slbp(["skill-param", "get"]) == "a\n"


@pytest.fixture
def remote(monkeypatch):
    calls = []
    monkeypatch.setattr(
        demo_server, "connect", lambda config: SimpleNamespace(host="h")
    )

    def run_with_stdin(conn, command, data):
        calls.append(data)
        return (5, "remote said no") if b"bad" in data else (0, "ok")

    monkeypatch.setattr(demo_server, "run_with_stdin", run_with_stdin)
    return calls


def items(*values):
    return [demo_server.RemoteSet(f"item{i}", ["x"], v) for i, v in enumerate(values)]


def test_sync_stops_at_first_failure_without_showing_values(remote, capsys):
    with pytest.raises(SystemExit) as exc:
        demo_server.sync(CONFIG, items("SECRET1", "bad", "SECRET3"), dry_run=False)
    assert exc.value.code == 5
    assert len(remote) == 2
    out, err = capsys.readouterr()
    assert "SECRET" not in out + err
    assert "remote said no" in err and "Not synced:" in err and "item2" in err


def test_dry_run_and_carriage_return_never_connect(remote, capsys):
    demo_server.sync(CONFIG, items("SECRET"), dry_run=True)
    assert "item0" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        demo_server.sync(CONFIG, items("ok", "ends\r"), dry_run=False)
    assert remote == []


def test_json_listings_hold_names_only(monkeypatch):
    rows = [("p", "", "SECRET"), ("p", "é", "SECRET")]
    cursor = SimpleNamespace(execute=lambda sql, args: None, fetchall=lambda: rows)
    conn = SimpleNamespace(cursor=lambda: nullcontext(cursor))
    monkeypatch.setattr(
        service_token_cli,
        "get_pool",
        lambda: SimpleNamespace(get_connection=lambda: nullcontext(conn)),
    )
    result = CliRunner().invoke(service_token_cli.service_token, ["list", "--json"])
    assert json.loads(result.stdout) == [
        {"provider": "p", "name": ""},
        {"provider": "p", "name": "é"},
    ]

    monkeypatch.setattr(skill_param_cli, "list_skill_params", lambda skill: rows)
    result = CliRunner().invoke(skill_param_cli.skill_param, ["list", "--json", "p"])
    assert "SECRET" not in result.stdout
    assert json.loads(result.stdout)[1] == {"skill_name": "p", "name": "é"}


def test_run_with_stdin_sends_all_then_closes_stdin():
    events = []
    output = [b"Saved ", b"token", b""]

    class Channel:
        set_combine_stderr = lambda self, on: events.append(("combine", on))
        exec_command = lambda self, cmd: events.append(("exec", cmd))
        sendall = lambda self, data: events.append(("send", data))
        shutdown_write = lambda self: events.append(("eof",))
        recv = lambda self, n: output.pop(0)
        recv_exit_status = lambda self: 0
        close = lambda self: events.append(("close",))

    transport = SimpleNamespace(open_session=Channel)
    conn = SimpleNamespace(client=SimpleNamespace(get_transport=lambda: transport))
    assert demo_server.run_with_stdin(conn, "cmd", b"v\n") == (0, "Saved token")
    assert events == [
        ("combine", True),
        ("exec", "cmd"),
        ("send", b"v\n"),
        ("eof",),
        ("close",),
    ]
