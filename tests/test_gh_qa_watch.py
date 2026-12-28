from __future__ import annotations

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
