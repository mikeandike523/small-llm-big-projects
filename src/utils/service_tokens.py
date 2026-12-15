"""Resolve agent-supplied service token references to rows in `service_tokens`.

Kept apart from the web request tools so the rules for what a reference *means*
live in one place. Callers deal with their own syntax (e.g. stripping the
``service_token:`` prefix used in header values) and pass only the slug here.
"""

from typing import Any


def _provider_name_splits(slug: str) -> list[tuple[str, str]]:
    """Return every (provider, name) reading of slug, longest provider first.

    Both columns may contain ':', so 'a:b:c' can mean ('a:b', 'c') or
    ('a', 'b:c'). Trying the longest provider first gives a fixed order and
    extends the rule that the whole slug is tried as a provider before any
    split. Readings with an empty side are dropped, so a stray colon
    ('slack:') is reported as missing rather than guessed at.
    """
    parts = slug.split(":")
    splits = [
        (":".join(parts[:i]), ":".join(parts[i:])) for i in range(len(parts) - 1, 0, -1)
    ]
    return [(provider, name) for provider, name in splits if provider and name]


def resolve_service_token(cursor: Any, slug: str) -> str | None:
    """Return the token value for a '<provider>' or '<provider>:<name>' slug.

    Resolution order (first match wins):
      1. A provider exactly equal to the whole slug; its most recently created
         token is used, whatever its name.
      2. provider=<provider> and name=<name>, see _provider_name_splits.

    The whole-slug check comes first for backwards compatibility: providers may
    themselves contain ':', and such references worked before names were
    supported, so adding a named token must never change what they resolve to.

    An unknown name returns None instead of falling back to another of the
    provider's tokens, since that would silently send the wrong credential.

    Comparisons are BINARY because the columns' collation ignores case and
    accents, which would make "exact match" ambiguous. `id` breaks ties between
    tokens created within the same second (the resolution of created_at).
    """
    cursor.execute(
        """
        SELECT value
        FROM service_tokens
        WHERE BINARY provider = BINARY %s
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (slug,),
    )
    row = cursor.fetchone()
    if row is not None:
        return str(row[0])

    for provider, name in _provider_name_splits(slug):
        cursor.execute(
            """
            SELECT value
            FROM service_tokens
            WHERE BINARY provider = BINARY %s
              AND BINARY name = BINARY %s
            LIMIT 1
            """,
            (provider, name),
        )
        row = cursor.fetchone()
        if row is not None:
            return str(row[0])

    return None
