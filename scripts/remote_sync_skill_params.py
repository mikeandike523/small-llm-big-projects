"""Copy every skill param of the given skills from this machine to the demo server.

    pnpm run remote-sync-skill-params alpaca_trader [other_skill ...]

Values are read with `slbp skill-param get` here and stored with `slbp
skill-param set` there, through stdin. Remote params are overwritten, never
deleted. See scripts/demo_server.py for the config.
"""

import argparse
import json
from pathlib import Path
import sys

# Run as a file, so the repo root isn't importable on its own.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.demo_server import RemoteSet, load_config, local_slbp, sync


def collect(skills: list[str]) -> list[RemoteSet]:
    """Read every param of the skills locally, exiting if a skill has none."""
    items = []
    for skill in dict.fromkeys(skills):
        rows = json.loads(local_slbp(["skill-param", "list", "--json", "--", skill]))
        if not rows:
            raise SystemExit(f"No local skill params for skill '{skill}'.")
        for row in rows:
            path = f"{skill}.{row['name']}"
            items.append(
                RemoteSet(
                    label=path,
                    set_args=["skill-param", "set", "--", path],
                    value=local_slbp(["skill-param", "get", "--", path]),
                )
            )
    return items


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Copy skill params from this machine to the demo server.",
    )
    parser.add_argument("skills", nargs="+", metavar="SKILL_NAME")
    parser.add_argument(
        "--dry-run", action="store_true", help="list what would be synced and stop"
    )
    args = parser.parse_args(argv)
    config = {} if args.dry_run else load_config(("user", "hostname", "remote_slbp"))
    sync(config, collect(args.skills), args.dry_run)


if __name__ == "__main__":
    main()
