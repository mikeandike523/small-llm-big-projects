"""Shared helpers for the scripts that work on the demo server.

Configuration lives in demo-server-config.jsonc at the repo root (gitignored,
since it describes one person's setup). Each script requires only the keys it
uses:

    {
      "user": "deploy",
      "hostname": {
        "default": "demo.example.com",
        "on_dns_error": "demo-alt.local"
      },
      // remote-update-demo-server
      "command": "cd /path && git pull && pnpm run update-prod",
      // remote-sync-service-tokens, remote-sync-skill-params
      "remote_slbp": {
        // argv that runs a command where slbp is installed; [] for the SSH host itself
        "enter": ["multipass", "exec", "slbp-vm", "--"],
        "repo_dir": "/home/ubuntu/small-llm-big-projects"
      }
    }

Each hostname is an ~/.ssh/config Host alias, not necessarily a public DNS
name: the real HostName, port and identity (key) are resolved from
~/.ssh/config exactly the same way ``ssh demo.example.com`` does it, so
nothing secret needs to live in the config file. If the default alias's
HostName fails DNS resolution, the ``on_dns_error`` alias is tried instead
(e.g. one whose HostName is an mDNS ``.local`` address). The old shape,
``"hostname": "<alias>"``, is still accepted.
"""

from dataclasses import dataclass
from pathlib import Path
import shlex
import socket
import subprocess
import sys

# Modules, not names, so tests can patch them.
import fabric
import json5
from paramiko.config import SSHConfig

REPO_ROOT = Path(__file__).parent.parent.resolve()
CONFIG_PATH = REPO_ROOT / "demo-server-config.jsonc"


def load_config(required: tuple[str, ...]) -> dict:
    if not CONFIG_PATH.exists():
        sys.exit(
            f"Config file not found: {CONFIG_PATH}\n"
            f"Create one with at least these keys: {', '.join(required)}."
        )
    config = json5.loads(CONFIG_PATH.read_text())
    for key in required:
        if key not in config:
            sys.exit(f"Missing required config key: '{key}'")
    return config


def _host_aliases(hostname_cfg) -> list[str]:
    """Ordered ssh-config aliases to try: default first, then the DNS fallback."""
    if isinstance(hostname_cfg, str):
        return [hostname_cfg]
    if not isinstance(hostname_cfg, dict) or "default" not in hostname_cfg:
        sys.exit("'hostname' must be a string or an object with a 'default' key")
    aliases = [hostname_cfg["default"]]
    if hostname_cfg.get("on_dns_error"):
        aliases.append(hostname_cfg["on_dns_error"])
    return aliases


def connect(config: dict) -> fabric.Connection:
    """Open an SSH connection, falling back to the alternate alias on DNS failure."""
    ssh_config_path = Path.home() / ".ssh" / "config"
    if not ssh_config_path.exists():
        sys.exit(f"SSH config not found: {ssh_config_path}")
    ssh_cfg = SSHConfig()
    with ssh_config_path.open("r") as f:
        ssh_cfg.parse(f)

    aliases = _host_aliases(config["hostname"])
    for i, alias in enumerate(aliases):
        host_entry = ssh_cfg.lookup(alias)
        if not host_entry.get("hostname"):
            sys.exit(f"Host '{alias}' not found in {ssh_config_path}")
        conn = fabric.Connection(
            host=host_entry["hostname"],
            user=config["user"],
            port=int(host_entry.get("port", 22)),
            connect_kwargs={"key_filename": host_entry.get("identityfile", [])},
        )
        print(
            f"Connecting to {config['user']}@{conn.host} (ssh alias '{alias}') ...",
            flush=True,
        )
        try:
            conn.open()
        except socket.gaierror as e:
            if i == len(aliases) - 1:
                sys.exit(f"DNS lookup failed for '{conn.host}': {e}")
            print(
                f"DNS lookup failed for '{conn.host}' ({e}); trying fallback ...",
                flush=True,
            )
            continue
        # Remote output is UTF-8; invoke otherwise decodes with the Windows
        # locale codepage.
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="replace")
        return conn
    raise AssertionError("unreachable: the last alias either connects or exits")


def remote_slbp_command(config: dict, args: list[str]) -> str:
    """Shell command that runs `slbp <args>` on the demo server, fully quoted."""
    remote = config["remote_slbp"]
    enter, repo_dir = remote.get("enter", []), remote.get("repo_dir")
    if not isinstance(enter, list) or not all(isinstance(a, str) for a in enter):
        sys.exit("'remote_slbp.enter' must be a list of strings")
    if not isinstance(repo_dir, str) or not repo_dir:
        sys.exit("'remote_slbp.repo_dir' must be a non-empty string")
    # A login shell, so PATH matches an interactive one (nvm, pnpm, ...).
    inner = f"cd {shlex.quote(repo_dir)} && ./slbp {shlex.join(args)}"
    return shlex.join([*enter, "bash", "-lc", inner])


def run_with_stdin(conn: fabric.Connection, command: str, data: bytes):
    """Run command over SSH with data on its stdin; return (exit code, output).

    Uses the channel directly: Fabric's own stdin forwarding sends one
    character at a time, with a pause after each.
    """
    channel = conn.client.get_transport().open_session()
    try:
        channel.set_combine_stderr(True)
        channel.exec_command(command)
        channel.sendall(data)
        channel.shutdown_write()
        output = b""
        while chunk := channel.recv(32768):
            output += chunk
        return channel.recv_exit_status(), output.decode("utf-8", errors="replace")
    finally:
        channel.close()


def local_slbp(args: list[str]) -> str:
    """Run `slbp <args>` on this machine and return its stdout.

    One trailing newline is dropped, the one slbp adds after a value. Exits
    with slbp's error message if it fails.
    """
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "main.py"), *args],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        sys.exit(f"Local 'slbp {args[0]} {args[1]}' failed: {message}")
    out = result.stdout
    return (out[:-1] if out.endswith(b"\n") else out).decode("utf-8")


@dataclass
class RemoteSet:
    """One value to store remotely with a `slbp ... set` command."""

    label: str  # shown to the user; never the value
    set_args: list[str]  # the set command up to, not including, VALUE
    value: str


def _value_transport(item: RemoteSet) -> tuple[list[str], bytes]:
    """Remote args and stdin for one value.

    The value goes through stdin so it never appears in a command line. `set`
    drops one trailing newline from stdin and rejects it empty, so an empty
    value is passed as an explicit "" argument instead (not a secret).
    """
    if item.value == "":
        return [*item.set_args, ""], b""
    return item.set_args, item.value.encode("utf-8") + b"\n"


def check_transportable(items: list[RemoteSet]) -> None:
    """Exit before connecting if any value can't be sent unchanged."""
    for item in items:
        if item.value.endswith("\r"):
            sys.exit(
                f"{item.label}: its value ends in a carriage return, which the "
                "remote `set` would strip. Nothing was synced."
            )


def sync(config: dict, items: list[RemoteSet], dry_run: bool) -> None:
    """Store every item remotely, stopping at the first failure."""
    check_transportable(items)
    if dry_run:
        print(f"Dry run: would sync {len(items)} value(s):")
        for item in items:
            print(f"  {item.label}")
        return

    conn = connect(config)
    print(f"Connected to {conn.host}. Syncing {len(items)} value(s) ...", flush=True)
    for done, item in enumerate(items):
        args, data = _value_transport(item)
        exit_code, output = run_with_stdin(
            conn, remote_slbp_command(config, args), data
        )
        if exit_code != 0:
            print(output.rstrip(), file=sys.stderr)
            print(f"Failed: {item.label} (exit code {exit_code}).", file=sys.stderr)
            if done:
                print(f"Already synced: {done} of {len(items)}.", file=sys.stderr)
            print("Not synced:", file=sys.stderr)
            for rest in items[done:]:
                print(f"  {rest.label}", file=sys.stderr)
            sys.exit(exit_code or 1)
        print(f"  synced {item.label}", flush=True)
    print("Sync completed successfully.")
