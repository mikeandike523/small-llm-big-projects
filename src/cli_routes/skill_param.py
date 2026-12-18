import click
from termcolor import colored

from src.cli_obj import cli
from src.utils.cli.stdin import value_or_stdin
from src.utils.skill_params import (
    get_skill_param,
    list_skill_params,
    parse_skill_param_path,
    set_skill_param,
    unset_skill_param,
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
@click.argument("skill_name", required=False)
def sub_cmd_list(skill_name: str | None):
    """List skill params, optionally for one skill."""
    rows = list_skill_params(skill_name)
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
