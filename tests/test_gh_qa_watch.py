from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import gh_qa_watch


def discussion(number: int = 1, *, age_days: float = 0, replies: int = 0, **fields: Any) -> dict:
    created = datetime.now(UTC) - timedelta(days=age_days)
    return {
        "title": f"Question {number}",
        "url": f"https://github.com/o/r/discussions/{number}",
        "bodyText": "",
        "createdAt": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "closed": False,
        "locked": False,
        "isAnswered": False,
        "category": {"isAnswerable": True},
        "comments": {"totalCount": replies},
        **fields,
    }


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def _run(found: dict[str, list[dict] | None], *options: str) -> int:
        monkeypatch.setattr(gh_qa_watch, "fetch", found.get)
        return gh_qa_watch.main([*options, "--state", str(tmp_path / "state/seen.json")])

    return _run


def test_a_question_is_listed_once(run, capsys) -> None:
    found = {"o/r": [discussion()]}
    assert run(found, "o/r") == 0
    assert "o/r: Question 1 (0 replies)" in capsys.readouterr().out
    assert run(found, "o/r") == 0
    assert capsys.readouterr().out == "No new questions.\n"


@pytest.mark.parametrize(
    "skipped",
    [
        discussion(isAnswered=True),
        discussion(closed=True),
        discussion(locked=True),
        discussion(category={"isAnswerable": False}),
        discussion(age_days=4),
        discussion(replies=2),
    ],
)
def test_discussions_that_need_no_answer_are_skipped(run, capsys, skipped) -> None:
    assert run({"o/r": [skipped]}, "o/r") == 0
    assert capsys.readouterr().out == "No new questions.\n"


def test_an_unreadable_repository_is_reported(run, capsys) -> None:
    assert run({"o/r": [discussion()], "o/missing": None}, "o/r", "o/missing") == 1
    output = capsys.readouterr()
    assert "Question 1" in output.out
    assert "Could not read o/missing" in output.err


@pytest.mark.parametrize(
    ("question", "option", "value"),
    [(discussion(age_days=5), "--days", "7"), (discussion(replies=3), "--max-replies", "3")],
)
def test_limits_can_be_changed(run, capsys, question, option, value) -> None:
    assert run({"o/r": [question]}, "o/r") == 0
    assert "Question 1" not in capsys.readouterr().out
    assert run({"o/r": [question]}, "o/r", option, value) == 0
    assert "Question 1" in capsys.readouterr().out


def test_repositories_can_come_from_a_file(run, capsys, tmp_path) -> None:
    repos = tmp_path / "repos.txt"
    repos.write_text("# favourites\no/a\n\no/b  # second\n")
    found = {"o/a": [discussion(1)], "o/b": [discussion(2)]}
    assert run(found, "o/a", "--repos-file", str(repos)) == 0
    output = capsys.readouterr().out
    assert output.count("Question 1") == 1
    assert "o/b: Question 2" in output


@pytest.mark.parametrize("options", [[], ["--repos-file", "missing.txt"]])
def test_missing_repositories_are_a_usage_error(run, capsys, options) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run({}, *options)
    assert exit_info.value.code == 2
    assert (options or ["--repos-file"])[-1] in capsys.readouterr().err.splitlines()[-1]


def test_json_output(run, capsys) -> None:
    question = discussion(replies=1)
    assert run({"o/r": [question]}, "o/r", "--json") == 0
    assert json.loads(capsys.readouterr().out) == [
        {
            "repo": "o/r",
            "title": "Question 1",
            "url": question["url"],
            "created_at": question["createdAt"],
            "replies": 1,
        }
    ]
    assert run({"o/r": [question]}, "o/r", "--json") == 0
    assert json.loads(capsys.readouterr().out) == []


def test_a_stalled_connection_is_given_up(monkeypatch) -> None:
    timeouts = []

    def stall(command: list[str], *, timeout: float, **_: Any) -> None:
        timeouts.append(timeout)
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(subprocess, "run", stall)
    assert gh_qa_watch.fetch("o/r") is None
    assert timeouts == [15]


@pytest.mark.parametrize("content", ["", '["https://', "{}", "[1]"])
def test_a_damaged_state_file_is_reported_and_kept(run, capsys, tmp_path, content) -> None:
    state = tmp_path / "state/seen.json"
    state.parent.mkdir()
    state.write_text(content)
    with pytest.raises(SystemExit) as exit_info:
        run({"o/r": [discussion()]}, "o/r")
    assert exit_info.value.code == 2
    assert f"cannot read {state}" in capsys.readouterr().err
    assert state.read_text() == content


def test_an_interrupted_save_keeps_the_old_state(monkeypatch, tmp_path) -> None:
    state = tmp_path / "seen.json"
    gh_qa_watch.save_seen(state, {"old"})

    def interrupt(*_: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        gh_qa_watch.save_seen(state, {"new"})
    assert gh_qa_watch.load_seen(state) == {"old"}


def test_newest_questions_come_first(run, capsys) -> None:
    found = {
        "o/a": [discussion(1, age_days=1), discussion(2, age_days=2)],
        "o/b": [discussion(3), discussion(4, age_days=1.5)],
    }
    assert run(found, "o/a", "o/b", "--json") == 0
    titles = [question["title"] for question in json.loads(capsys.readouterr().out)]
    assert titles == ["Question 3", "Question 1", "Question 4", "Question 2"]


def test_all_includes_questions_already_shown(run, capsys) -> None:
    found = {"o/r": [discussion(1), discussion(2, isAnswered=True)]}
    assert run(found, "o/r") == 0
    capsys.readouterr()
    assert run(found, "o/r", "--all") == 0
    output = capsys.readouterr().out
    assert "Question 1" in output
    assert "Question 2" not in output


def test_excerpt_shows_the_start_of_the_question(run, capsys) -> None:
    found = {"o/r": [discussion(bodyText="How do I\n\n\x1b[31mskip a test?"), discussion(2)]}
    assert run(found, "o/r", "--all") == 0
    assert "How do I" not in capsys.readouterr().out
    assert run(found, "o/r", "--all", "--excerpt", "15") == 0
    assert "\n  How do I [31msk...\n" in capsys.readouterr().out
    assert run(found, "o/r", "--all", "--excerpt", "100") == 0
    assert "\n  How do I [31mskip a test?\n" in capsys.readouterr().out
