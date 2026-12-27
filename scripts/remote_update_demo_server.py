"""Update the demo server by SSHing in and running the configured "command".

See scripts/demo_server.py for the config file and how hosts are resolved.
"""

from pathlib import Path
import sys

from invoke.exceptions import UnexpectedExit

# Run as a file, so the repo root isn't importable on its own.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.demo_server import connect, load_config

config = load_config(("user", "hostname", "command"))
conn = connect(config)
print(f"Connected to {conn.host}. Starting remote update ...", flush=True)
try:
    conn.run(config["command"], echo=True, encoding="utf-8")
except UnexpectedExit as e:
    exit_code = e.result.exited or 1
    print(f"Remote update failed with exit code {exit_code}.", file=sys.stderr)
    sys.exit(exit_code)
print("Remote update completed successfully.")
