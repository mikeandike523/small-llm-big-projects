import json

import click
from termcolor import colored

from src.cli_obj import cli
from src.utils.cli.json_edit_args import (
    JSON_EDIT_USAGE,
    PrettyPrintCommand,
    parse_json_edit_args,
)
from src.utils.cli.stdin import value_or_stdin
from src.utils.json_edit import apply_edits, pretty_print
from src.utils.json_edit_errors import JsonEditArgsError, JsonEditError
from src.utils.skill_params import (
    SkillParamNotSetError,
    get_skill_param,
    list_skill_params,
    parse_skill_param_path,
    set_skill_param,
    unset_skill_param,
    update_skill_param,
)


def _parse_path(
    ctx: click.Context, param: click.Parameter, value: str
) -> tuple[str, str]:
    try:
        return parse_skill_param_path(value)
    except ValueError as exc:
        raise click.BadParameter(str(exc), ctx=ctx, param=param) from exc


@cli.group(name="skill-param")
def skill_param():
    """Non-secret configuration for skills, addressed as SKILL_NAME.PARAM.

    Values are plain strings shared by all projects. Use "slbp service-token"
    for secrets.
    """


@skill_param.command(name="set")
@click.argument("path", metavar="SKILL_NAME.PARAM", callback=_parse_path)
@click.argument("value", required=False, callback=value_or_stdin)
def sub_cmd_set(path: tuple[str, str], value: str):
    """Set a skill param. VALUE is read from stdin if omitted.

    \b
    Examples:
        slbp skill-param set my_skill.accounts-list "abc012 erf45 99281"
        jq -c .accounts config.json | slbp skill-param set my_skill.accounts-list

    The skill name is not checked, since custom skills belong to projects.
    """
    set_skill_param(*path, value)
    click.echo(f"Set '{'.'.join(path)}'")


@skill_param.command(name="get")
@click.argument("path", metavar="SKILL_NAME.PARAM", callback=_parse_path)
def sub_cmd_get(path: tuple[str, str]):
    """Print a skill param's value and nothing else."""
    value = get_skill_param(*path)
    if value is None:
        raise click.ClickException(f"'{'.'.join(path)}' is not set.")
    # Bytes, so Windows doesn't rewrite the value's newlines as \r\n.
    click.echo(value.encode("utf-8"))


@skill_param.command(name="list")
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print a JSON array of {skill_name, name} objects, without values.",
)
@click.argument("skill_name", required=False)
def sub_cmd_list(as_json: bool, skill_name: str | None):
    """List skill params, optionally for one skill."""
    rows = list_skill_params(skill_name)
    if as_json:
        names = [{"skill_name": s, "name": n} for s, n, _ in rows]
        click.echo(json.dumps(names, ensure_ascii=False))
        return
    if not rows:
        suffix = f" for skill '{skill_name}'" if skill_name else ""
        click.echo(f"No skill params set{suffix}.")
        return

    current_skill = None
    for skill, name, value in rows:
        if skill != current_skill:
            if current_skill is not None:
                click.echo("")
            click.echo(colored(f"-- {skill} --", "magenta", attrs=["bold"]))
            current_skill = skill
        label = colored(name, "blue")
        if "\n" in value:
            click.echo(f"  {label}:")
            for line in value.splitlines():
                click.echo(f"    {line}")
        else:
            click.echo(f"  {label}: {value}")


@skill_param.command(name="unset")
@click.argument("path", metavar="SKILL_NAME.PARAM", callback=_parse_path)
def sub_cmd_unset(path: tuple[str, str]):
    """Remove a skill param."""
    display = ".".join(path)
    if unset_skill_param(*path):
        click.echo(f"Unset '{display}'")
    else:
        click.echo(f"'{display}' is not set.")


# Everything after the param name goes to the JSON editor engine as is.
@skill_param.command(
    name="edit-json", context_settings={"allow_interspersed_args": False}
)
@click.argument("path", metavar="SKILL_NAME.PARAM", callback=_parse_path)
@click.argument("edit_args", metavar="ACTION ...", nargs=-1, type=click.UNPROCESSED)
def sub_cmd_edit_json(path: tuple[str, str], edit_args: tuple[str, ...]):
    """Edit a skill param whose value is JSON.

    \b
    Actions:
        set -p PATH (-v VALUE | -s STRING) [-p PATH ...]
        unset -p PATH [-p PATH ...]
        pretty-print

    \b
    Examples:
        slbp skill-param set trading.accounts "{}"
        slbp skill-param edit-json trading.accounts set -p main -v "{}"
        slbp skill-param edit-json trading.accounts set -p main.type -v paper -p main.id -s 12345
        slbp skill-param edit-json trading.accounts unset -p main.type
        slbp skill-param edit-json trading.accounts pretty-print

    PATH is dot-separated, and everything before its last key must already
    exist. -v stores valid JSON as JSON and anything else as a string; -s always
    stores a string. Edits apply in order, and if one fails nothing is saved.
    """
    display = ".".join(path)
    try:
        command = parse_json_edit_args(edit_args)
        if isinstance(command, PrettyPrintCommand):
            value = get_skill_param(*path)
            if value is None:
                raise SkillParamNotSetError(f"'{display}' is not set.")
            click.echo(pretty_print(value).encode("utf-8"))
            return
        update_skill_param(*path, lambda text: apply_edits(text, command.edits))
    except JsonEditArgsError as exc:
        raise click.UsageError(f"{exc}\n\nActions:\n{JSON_EDIT_USAGE}") from exc
    except (JsonEditError, SkillParamNotSetError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Updated '{display}'")
