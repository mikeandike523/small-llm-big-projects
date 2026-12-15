"""Service token slug resolution and header substitution (no database)."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from src.utils.http import helpers
from src.utils.service_tokens import resolve_service_token


class FakeCursor:
    """Answers the resolver's two queries from (provider, name, value) rows.

    Rows are listed oldest first.
    """

    def __init__(self, rows):
        self.rows = rows
        self.result = None

    def execute(self, sql, params):
        matches = [r for r in self.rows if r[: len(params)] == params]
        self.result = (matches[-1][2],) if matches else None

    def fetchone(self):
        return self.result


ROWS = [
    ("slack", "bot", "slack-bot"),
    ("slack", "app", "slack-app"),
    ("acme:eu", "", "acme-eu-provider"),
    ("acme", "eu", "acme-eu-named"),
    ("a:b", "c", "long-provider"),
    ("a", "b:c", "short-provider"),
    ("x", "y:z", "colon-name"),
]


@pytest.mark.parametrize(
    "slug, expected",
    [
        ("slack", "slack-app"),  # most recent
        ("slack:bot", "slack-bot"),
        ("slack:nope", None),  # no fallback to another slack token
        ("slack:", None),
        (":bot", None),
        ("acme:eu", "acme-eu-provider"),  # whole-slug provider wins
        ("a:b:c", "long-provider"),
        ("x:y:z", "colon-name"),
        ("unknown", None),
    ],
)
def test_resolve_service_token(slug, expected):
    assert resolve_service_token(FakeCursor(ROWS), slug) == expected


def test_load_keys_tokens_by_requested_slug(monkeypatch):
    conn = SimpleNamespace(cursor=lambda: nullcontext(FakeCursor(ROWS)))
    pool = SimpleNamespace(get_connection=lambda: nullcontext(conn))
    monkeypatch.setattr(helpers, "get_pool", lambda: pool)

    tokens, missing = helpers.load_latest_service_tokens_from_db(
        [" slack:bot ", "slack:app", "slack:bot", "slack:nope", ""]
    )

    assert tokens == {"slack:bot": "slack-bot", "slack:app": "slack-app"}
    assert missing == ["slack:nope"]


@pytest.mark.parametrize("order", [["slack", "slack:bot"], ["slack:bot", "slack"]])
def test_header_substitution_handles_prefix_slugs(order):
    values = {"slack": "AAA", "slack:bot": "BBB"}
    headers = {
        "Authorization": "Bearer service_token:slack:bot",
        "X-Other": "service_token:slack",
        "X-Plain": "untouched",
    }

    assert helpers.apply_service_tokens_to_headers(
        headers, {slug: values[slug] for slug in order}
    ) == {"Authorization": "Bearer BBB", "X-Other": "AAA", "X-Plain": "untouched"}


def test_header_substitution_does_not_rescan_token_values():
    tokens = {"first": r"service_token:b\1", "b": "BBB"}
    assert helpers.apply_service_tokens_to_headers(
        {"X": "service_token:first"}, tokens
    ) == {"X": r"service_token:b\1"}
