import contextlib
import io
import os
from pathlib import Path
import runpy
import shutil
import subprocess

import fabric
from invoke.exceptions import UnexpectedExit
from invoke.runners import Result
import json5
import pytest

ROOT = Path(__file__).resolve().parent.parent


class CaptureStream(io.StringIO):
    def reconfigure(self, **_kwargs):
        pass


@pytest.mark.parametrize("exit_code", [None, 37])
def test_remote_update_reports_result_without_traceback(
    monkeypatch, tmp_path, exit_code
):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    (ssh_dir / "config").write_text("Host demo\n  HostName demo.example\n")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(
        json5,
        "loads",
        lambda _text: {"user": "deploy", "hostname": "demo", "command": "update"},
    )

    class FakeConnection:
        def __init__(self, host, **_kwargs):
            self.host = host

        def open(self):
            pass

        def run(self, command, **_kwargs):
            assert command == "update"
            if exit_code is not None:
                raise UnexpectedExit(Result(command=command, exited=exit_code))

    monkeypatch.setattr(fabric, "Connection", FakeConnection)
    stdout, stderr = CaptureStream(), CaptureStream()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        if exit_code is None:
            runpy.run_path(str(ROOT / "scripts" / "remote_update_demo_server.py"))
        else:
            with pytest.raises(SystemExit) as exc:
                runpy.run_path(str(ROOT / "scripts" / "remote_update_demo_server.py"))
            assert exc.value.code == exit_code

    assert "Connected to demo.example. Starting remote update" in stdout.getvalue()
    if exit_code is None:
        assert "Remote update completed successfully." in stdout.getvalue()
        assert stderr.getvalue() == ""
    else:
        assert f"Remote update failed with exit code {exit_code}." in stderr.getvalue()
        assert "Traceback" not in stderr.getvalue()
        assert "completed successfully" not in stdout.getvalue()


def bash_executable():
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            candidate = Path(git).resolve().parent.parent / "bin" / "bash.exe"
            if candidate.exists():
                return str(candidate)
    return shutil.which("bash")


@pytest.mark.parametrize(
    ("failure", "exit_code", "expected_phase"),
    [
        ("", 0, "Production update completed"),
        ("build", 23, "Building UI"),
        ("chmod", 42, "Setting executable permission for ./slbp"),
    ],
)
def test_update_prod_reports_progress_and_failure(
    tmp_path, failure, exit_code, expected_phase
):
    bash = bash_executable()
    if not bash:
        pytest.skip("Bash is not available")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("proxy-server", "ui", "server", "scripts", "tool_tests"):
        (tmp_path / name).mkdir()
    (tmp_path / "slbp").write_text("")
    for path in (
        "python_in_env.sh",
        "server/migration-runner.sh",
        "server/setup_piston.sh",
    ):
        (tmp_path / path).write_text("#!/bin/bash\nexit 0\n")

    commands = {
        "uname": "echo Linux",
        "chmod": 'if [ "$FAIL_STEP" = chmod ]; then exit 42; fi',
        "pnpm": 'if [ "$FAIL_STEP" = build ] && [ "$1" = run ]; then exit 23; fi',
        "sudo": "exit 0",
        "sleep": "exit 0",
    }
    for name, body in commands.items():
        path = bin_dir / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = os.pathsep.join((str(bin_dir), str(Path(bash).parent), env["PATH"]))
    env["FAIL_STEP"] = failure
    result = subprocess.run(
        [
            bash,
            "-c",
            'export PATH="$(cd "$1" && pwd):$PATH"; source "$2"',
            "update-test",
            str(bin_dir),
            str(ROOT / "scripts" / "update-prod.sh"),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == exit_code, result.stderr
    assert "Installing Python dependencies" in result.stdout or failure == "chmod"
    if failure:
        assert expected_phase in result.stderr
        assert f"exit code {exit_code}" in result.stderr
        assert "line " in result.stderr
        assert "Production update completed" not in result.stdout
    else:
        assert expected_phase in result.stdout
        assert "Checking slbp service status" in result.stdout
        assert not result.stderr
