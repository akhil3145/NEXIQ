"""The scoring code itself. A wrong scorer would make every reported number wrong."""

import re
from collections import Counter

import pytest

from evaluation.evaluate import answer_correct, load_tasks, run_task, score, summarize
from llm import LLMError

TASK = {
    "id": "t",
    "question": "?",
    "expected_tools": ["search_notes"],
    "answer_must_match": [r"\b400\b", r"\b60\b"],
}


def test_the_question_set_is_complete_and_consistent():
    tasks = load_tasks()
    assert len(tasks) == len({t["id"] for t in tasks}) == 15
    assert len(Counter(t["category"] for t in tasks)) == 7
    for task in tasks:
        assert task["should_use_tool"] is bool(task["expected_tools"])
        assert set(task["expected_tools"]) <= {"search_notes", "read_github_file"}
        assert task["criteria"] and task["answer_must_match"]
        for pattern in task["answer_must_match"]:
            re.compile(pattern)


@pytest.mark.parametrize(
    ("used", "answer", "tools_ok", "answer_ok"),
    [
        (["search_notes"], "400 tokens, overlap 60", True, True),
        (["search_notes", "search_notes"], "400 and 60", True, True),
        ([], "400 and 60", False, True),
        (["search_notes", "read_github_file"], "400", False, False),
        (["search_notes"], "4000 and 600", True, False),
    ],
)
def test_scoring(used, answer, tools_ok, answer_ok):
    assert score(TASK, used, answer) == {"tools_correct": tools_ok, "answer_auto": answer_ok}


def test_manual_verdict_overrides_and_errors_count_as_wrong():
    def row(auto, manual, error=None):
        return {"tools_correct": True, "answer_auto": auto, "manual_verdict": manual, "error": error}

    rows = [row(True, None), row(True, False), row(False, True), row(True, True, "quota")]
    assert [answer_correct(r) for r in rows] == [True, False, True, False]
    assert summarize(rows)["answers_correct_final"] == 2


async def test_a_technical_failure_is_recorded_not_hidden():
    class Broken:
        async def ask(self, question):
            raise LLMError("quota used up")

    row = await run_task(Broken, TASK)
    assert row["error"] == "quota used up"
    assert row["tools_correct"] is False and answer_correct(row) is False
