"""Copy service tokens from this machine to the demo server.

    pnpm run remote-sync-service-tokens -p alpaca_trader.keys -a -p alpaca_trader -n paper

Each -a (every name, including the unnamed token) or -n NAME applies to the
-p before it; -n "" is the unnamed token. Providers match exactly. Values are
read with `slbp service-token echo` here and stored with `slbp service-token
set` there, through stdin. Remote tokens are overwritten, never deleted.
See scripts/demo_server.py for the config.
"""

import argparse
import json
from pathlib import Path
import sys

# Run as a file, so the repo root isn't importable on its own.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.demo_server import RemoteSet, load_config, local_slbp, sync


class _Provider(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        namespace.selections.append({"provider": value, "all": False, "names": []})


class _ForLastProvider(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if not namespace.selections:
            parser.error(f"{option_string} must follow a -p PROVIDER")
        selection = namespace.selections[-1]
        if self.dest == "all":
            selection["all"] = True
        else:
            selection["names"].append(value)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Copy service tokens from this machine to the demo server.",
    )
    parser.set_defaults(selections=[])
    parser.add_argument("-p", "--provider", action=_Provider, help="exact provider")
    parser.add_argument(
        "-a",
        "--all",
        action=_ForLastProvider,
        nargs=0,
        help="every name of the preceding provider",
    )
    parser.add_argument(
        "-n",
        "--name",
        action=_ForLastProvider,
        help="one name of the preceding provider",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="list what would be synced and stop"
    )
    args = parser.parse_args(argv)
    if not args.selections:
        parser.error("give at least one -p PROVIDER followed by -a or -n NAME")
    for selection in args.selections:
        if not selection["all"] and not selection["names"]:
            parser.error(f"-p {selection['provider']} needs -a or -n NAME after it")
    return args


def _display(provider: str, name: str) -> str:
    return f"{provider} / {name or '(no name)'}"


def collect(selections) -> list[RemoteSet]:
    """Read every selected token locally, exiting if any is missing."""
    wanted: dict[str, set[str] | None] = {}  # None = all names
    for s in selections:
        previous = wanted.get(s["provider"], set())
        if s["all"] or previous is None:
            wanted[s["provider"]] = None
        else:
            wanted[s["provider"]] = previous | set(s["names"])

    items = []
    for provider, names in wanted.items():
        listed = local_slbp(["service-token", "list", "--json", "--provider", provider])
        # Oldest first, so a lookup by provider alone picks the same newest
        # token remotely once these are first created there.
        local_names = [row["name"] for row in json.loads(listed)]
        if not local_names:
            raise SystemExit(f"No local service tokens for provider '{provider}'.")
        missing = sorted((names or set()) - set(local_names))
        if missing:
            shown = ", ".join(_display(provider, n) for n in missing)
            raise SystemExit(f"Not stored locally: {shown}. Nothing was synced.")
        for name in local_names:
            if names is not None and name not in names:
                continue
            value = local_slbp(["service-token", "echo", "-y", "--", provider, name])
            items.append(
                RemoteSet(
                    label=_display(provider, name),
                    set_args=["service-token", "set", "-n", name, "--", provider],
                    value=value,
                )
            )
    return items


def main(argv=None):
    args = parse_args(argv)
    config = {} if args.dry_run else load_config(("user", "hostname", "remote_slbp"))
    sync(config, collect(args.selections), args.dry_run)


if __name__ == "__main__":
    main()
