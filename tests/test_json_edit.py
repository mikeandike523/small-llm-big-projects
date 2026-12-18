"""JSON editor engine and `skill-param edit-json` (no database)."""

import json

import pytest
from click.testing import CliRunner

from src.cli_routes import skill_param as skill_param_cli
from src.utils import json_edit_errors as errors
from src.utils.cli.json_edit_args import PrettyPrintCommand, parse_json_edit_args
from src.utils.json_edit import apply_edits, pretty_print


def run(document, *args):
    text = apply_edits(json.dumps(document), parse_json_edit_args(args).edits)
    return json.loads(text)


@pytest.mark.parametrize(
    "document, args, expected",
    [
        ({}, ["set", "-p", "18FGH", "-v", "{}"], {"18FGH": {}}),
        ({"a": 1}, ["set", "-p", "a", "-v", "2"], {"a": 2}),
        ({"a": {}}, ["set", "-pa.type", "-vpaper"], {"a": {"type": "paper"}}),
        # Pairs apply in order, so a parent can be created first.
        ({}, ["set", "-p", "a", "-v", "{}", "-p", "a.b", "-v", "1"], {"a": {"b": 1}}),
        # Numeric segments are keys of objects and indexes of lists.
        ({"1": {}}, ["set", "-p", "1.2", "-v", "x"], {"1": {"2": "x"}}),
        ({"l": [1, 2]}, ["set", "-p", "l.1", "-v", "9"], {"l": [1, 9]}),
        ({"a": 1, "b": {"c": 2}}, ["unset", "-p", "a", "-p", "b.c"], {"b": {}}),
        ({"l": [1, 2]}, ["unset", "-p", "l.0"], {"l": [2]}),
    ],
)
def test_edits(document, args, expected):
    assert run(document, *args) == expected


@pytest.mark.parametrize(
    "flag, raw, stored",
    [
        ("-v", "paper", "paper"),
        ("-v", "-5", -5),
        ("-v", "true", True),
        ("-v", "", ""),
        ("-v", "NaN", "NaN"),  # not JSON, though Python would accept it
        ("-v", "1e999", "1e999"),
        ("-v", '"mystr"', "mystr"),
        ("-s", '"mystr"', '"mystr"'),
        ("-s", "12345678", "12345678"),
        ("-s", "{}", "{}"),
    ],
)
def test_value_types(flag, raw, stored):
    result = run({}, "set", "-p", "k", flag, raw)["k"]
    assert (type(result), result) == (type(stored), stored)


@pytest.mark.parametrize(
    "args, error",
    [
        ([], errors.UnknownActionError),
        (["sett"], errors.UnknownActionError),
        (["set"], errors.InvalidArgumentsError),
        (["set", "-p", "a"], errors.InvalidArgumentsError),
        (["set", "-p", "a", "-v"], errors.InvalidArgumentsError),
        (["set", "-v", "1"], errors.InvalidArgumentsError),
        (["set", "-p", "a", "-p", "b", "-v", "1"], errors.InvalidArgumentsError),
        (["set", "-p", "a", "-v", "1", "-v", "2"], errors.InvalidArgumentsError),
        (["set", "-p", "a", "-v", "1", "extra"], errors.InvalidArgumentsError),
        (["unset"], errors.InvalidArgumentsError),
        (["unset", "-p", "a", "-v", "1"], errors.InvalidArgumentsError),
        (["pretty-print", "x"], errors.InvalidArgumentsError),
        (["set", "-p", "a", "-v", "{a:1}"], errors.InvalidJsonValueError),
    ],
)
def test_argument_errors(args, error):
    with pytest.raises(error):
        parse_json_edit_args(args)


@pytest.mark.parametrize(
    "args, error",
    [
        (["set", "-p", "a..b", "-v", "1"], errors.InvalidPathError),
        (["set", "-p", "", "-v", "1"], errors.InvalidPathError),
        (["set", "-p", "nope.b", "-v", "1"], errors.PathNotFoundError),
        (["set", "-p", "l.1", "-v", "1"], errors.PathNotFoundError),
        (["set", "-p", "l.x", "-v", "1"], errors.PathNotFoundError),
        (["unset", "-p", "nope"], errors.PathNotFoundError),
        (["set", "-p", "s.b", "-v", "1"], errors.NotAContainerError),
    ],
)
def test_edit_errors(args, error):
    with pytest.raises(error):
        run({"l": [0], "s": "text"}, *args)


def test_document_must_be_json():
    with pytest.raises(errors.InvalidJsonDocumentError):
        apply_edits("abc def", [])
    with pytest.raises(errors.InvalidJsonDocumentError):
        pretty_print("abc def")


def test_pretty_print():
    assert parse_json_edit_args(["pretty-print"]) == PrettyPrintCommand()
    assert pretty_print('{"é":[1]}') == '{\n  "é": [\n    1\n  ]\n}'


@pytest.fixture
def store(monkeypatch):
    values = {("s", "k"): "{}"}

    def update(skill, name, transform):
        if (skill, name) not in values:
            raise skill_param_cli.SkillParamNotSetError("not set")
        values[skill, name] = transform(values[skill, name])

    monkeypatch.setattr(skill_param_cli, "update_skill_param", update)
    monkeypatch.setattr(skill_param_cli, "get_skill_param", lambda *a: values.get(a))
    return values


def invoke(*args):
    return CliRunner().invoke(skill_param_cli.skill_param, ["edit-json", *args])


def test_cli_passes_rest_args_through(store):
    result = invoke("s.k", "set", "-p", "a", "-v", "{}", "-pa.n", "-v", "-5")
    assert result.exit_code == 0, result.output
    assert store["s", "k"] == '{"a":{"n":-5}}'
    assert invoke("s.k", "pretty-print").stdout_bytes.startswith(b'{\n  "a"')


@pytest.mark.parametrize(
    "args, exit_code",
    [
        (["s.k"], 2),
        (["s.k", "set", "-p", "a"], 2),
        (["s.k", "set", "-p", "a", "-v", "1", "-p", "x.y", "-v", "2"], 1),
        (["s.missing", "set", "-p", "a", "-v", "1"], 1),
        (["s.missing", "pretty-print"], 1),
    ],
)
def test_cli_errors_save_nothing(store, args, exit_code):
    result = invoke(*args)
    assert result.exit_code == exit_code
    assert "Error: " in result.output
    assert store == {("s", "k"): "{}"}
