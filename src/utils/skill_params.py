"""Non-secret, per-skill configuration stored in `skill_params`.

Values are opaque strings: the consumer decides whether one is JSON,
space-delimited, etc. Secrets belong in `service_tokens` instead.
"""

from collections.abc import Callable

from src.data import get_pool

_MAX_NAME_LENGTH = 255  # column width


class SkillParamNotSetError(Exception):
    """An operation needed an existing param, but it is not set."""


def parse_skill_param_path(path: str) -> tuple[str, str]:
    """Split '<skill_name>.<param>' at the first dot.

    The param itself may contain dots: 'stocks.api.region' is param
    'api.region' of skill 'stocks'. Raises ValueError if the path is malformed.
    """
    skill_name, _, name = path.partition(".")
    if not skill_name or not name:
        raise ValueError(f"Expected <skill_name>.<param>, got {path!r}.")
    if any(ch.isspace() for ch in path):
        raise ValueError(f"Skill param names may not contain whitespace: {path!r}.")
    if max(len(skill_name), len(name)) > _MAX_NAME_LENGTH:
        raise ValueError(
            f"Skill and param names are limited to {_MAX_NAME_LENGTH} characters each."
        )
    return skill_name, name


def get_skill_param(skill_name: str, name: str) -> str | None:
    """Return the param's value exactly as stored, or None if it is not set."""
    with get_pool().get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT value FROM skill_params WHERE skill_name = %s AND name = %s",
                (skill_name, name),
            )
            row = cur.fetchone()
    return None if row is None else row[0]


def set_skill_param(skill_name: str, name: str, value: str) -> None:
    with get_pool().get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO skill_params (skill_name, name, value)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE value = VALUES(value)
                """,
                (skill_name, name, value),
            )
        conn.commit()


def update_skill_param(
    skill_name: str, name: str, transform: Callable[[str], str]
) -> None:
    """Replace the param's value with transform(current value).

    The row stays locked in between, so concurrent updates can't overwrite each
    other. If transform raises, the value is left as it was. Raises
    SkillParamNotSetError if the param is not set.
    """
    with get_pool().get_connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT value FROM skill_params
                    WHERE skill_name = %s AND name = %s
                    FOR UPDATE
                    """,
                    (skill_name, name),
                )
                row = cur.fetchone()
                if row is None:
                    raise SkillParamNotSetError(f"'{skill_name}.{name}' is not set.")
                cur.execute(
                    "UPDATE skill_params SET value = %s "
                    "WHERE skill_name = %s AND name = %s",
                    (transform(row[0]), skill_name, name),
                )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def unset_skill_param(skill_name: str, name: str) -> bool:
    """Delete the param. Returns False if it was not set."""
    with get_pool().get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM skill_params WHERE skill_name = %s AND name = %s",
                (skill_name, name),
            )
            deleted = cur.rowcount > 0
        conn.commit()
    return deleted


def list_skill_params(skill_name: str | None = None) -> list[tuple[str, str, str]]:
    """Return (skill_name, name, value) rows, for one skill or all of them."""
    where, args = (
        ("", ()) if skill_name is None else ("WHERE skill_name = %s", (skill_name,))
    )
    with get_pool().get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT skill_name, name, value FROM skill_params {where} "
                "ORDER BY skill_name, name",
                args,
            )
            return cur.fetchall()
