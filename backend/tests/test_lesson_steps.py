"""Step-by-step grammar lessons: skeleton, per-step practice, grading, and homework."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.lesson_steps import LessonOutline, exercise_batch_schema
from app.schemas.lessons import ExerciseContent, FillBlankEvaluation
from app.services.lesson_steps import (
    HOMEWORK_SIZE,
    generate_step_lesson,
    homework_slots,
)
from app.utils.lesson_exercises import answer_matches, word_order_tokens
from tests.conftest import make_study_plan

SLOTS = ["multiple_choice", "fill_blank", "word_order", "sentence_rewrite", "free_write"]


def _exercise(kind: str, tag: str) -> dict:
    """One valid raw exercise of each type, unique per tag."""
    return {
        "multiple_choice": {
            "type": kind,
            "question": f"Yesterday {tag} ___ home.",
            "options": ["went", "go", "goes", "going"],
            "correct": "went",
        },
        "fill_blank": {"type": kind, "question": f"{tag} ___ (see) it.", "correct": "saw"},
        "word_order": {
            "type": kind,
            "question": "Put the words in order.",
            "correct": f"{tag} walked to school.",
        },
        "sentence_rewrite": {
            "type": kind,
            "question": f"Make it negative: {tag} played.",
            "correct": f"{tag} did not play.",
        },
        "free_write": {
            "type": kind,
            "question": f"Write about {tag}.",
            "options": ["Use the past simple"],
            "correct": f"{tag} cooked.",
        },
    }[kind]


def _batch(tag: str):
    async def fake(messages, schema, **kwargs):
        return schema.model_validate({"exercises": [_exercise(kind, tag) for kind in SLOTS]})

    return fake


def _step_content() -> dict:
    return {
        "explanation": {"text": "The past.", "key_points": [], "examples": []},
        "steps": [
            {
                "id": "step-1",
                "kind": "grammar",
                "title": "Affirmative",
                "focus": "past simple affirmative",
                "text": "Add -ed.",
                "examples": [{"sentence": "I walked.", "note": ""}],
            }
        ],
        "exercises": [],
    }


async def _step_lesson(db_session, user_id, *, completed=False):
    from app.models.lesson import Lesson

    plan = await make_study_plan(
        db_session,
        user_id=user_id,
        cefr_level="A2",
        goals=["grammar"],
        duration_weeks=1,
        days_per_week=1,
        current_unit="",
        generated_plan={},
        is_active=True,
    )
    lesson = Lesson(
        study_plan_id=plan.id,
        title="Past simple",
        lesson_type="grammar",
        cefr_level="A2",
        week_number=1,
        day_number=1,
        content=_step_content(),
        is_completed=completed,
    )
    db_session.add(lesson)
    await db_session.commit()
    return lesson


@pytest.mark.parametrize(
    ("answer", "expected", "matches"),
    [
        ("i didn’t go", "I didn't go.", True),
        ("in to", "into", False),
        ("私は行きました", "私は 行きました。", True),
        ("I go", "I went.", False),
        ("", "went", False),
    ],
)
def test_answer_matches(answer, expected, matches):
    assert answer_matches(answer, expected) is matches


def test_word_order_tokens_are_cut_by_code_for_spaced_languages():
    assert word_order_tokens("I walked home.", ["wrong"]) == ["I", "walked", "home"]
    assert word_order_tokens("私は行きました。", ["私は", "行き", "ました"]) == [
        "私は",
        "行き",
        "ました",
    ]
    assert word_order_tokens("私は行きました。", ["私は", "食べ", "ました"]) is None
    assert word_order_tokens("I am.", None) is None


def test_batch_keeps_one_usable_exercise_per_slot():
    schema = exercise_batch_schema(SLOTS, len(SLOTS) - 1, set())
    leaked = _exercise("word_order", "Ann") | {"question": "Order: Ann walked to school."}
    raw = [_exercise(kind, "Bo") for kind in reversed(SLOTS) if kind != "word_order"]

    batch = schema.model_validate({"exercises": [leaked, {"type": "nonsense"}, *raw]})

    assert [item.type for item in batch.exercises] == [k for k in SLOTS if k != "word_order"]
    with pytest.raises(ValueError, match="usable exercises"):
        schema.model_validate({"exercises": [leaked]})


def test_homework_gives_weak_concepts_more_exercises():
    slots = homework_slots(["step-1", "step-2"], [("step-1", 1.0), ("step-2", 0.0)])

    assert len(slots) == HOMEWORK_SIZE
    concepts = [step_id for _, step_id in slots]
    assert concepts.count("step-2") > concepts.count("step-1") >= 1
    assert slots[-1] == ("free_write", None)


@pytest.mark.asyncio
async def test_step_lesson_skeleton_has_steps_and_no_exercises():
    outline = LessonOutline.model_validate(
        {
            "title": "Past simple",
            "explanation": {"text": "The past.", "key_points": []},
            "steps": [{"title": "Affirmative", "focus": "affirmative", "text": "Add -ed."}],
            "vocabulary": [{"word": "walk", "definition": "move on foot", "example": "I walk."}],
            "grammar_refs": ["not-a-real-slug"],
        }
    )
    with patch(
        "app.services.lesson_steps.llm_adapter.structured_output",
        AsyncMock(return_value=outline),
    ):
        content = await generate_step_lesson("A2", "grammar", "Yesterday", 1, 1)

    assert [step["id"] for step in content["steps"]] == ["step-1", "vocabulary"]
    assert content["exercises"] == []
    assert content["grammar_refs"] == []


@pytest.mark.asyncio
async def test_step_exercises_are_written_once(client, test_user, db_session):
    user, headers = test_user
    lesson = await _step_lesson(db_session, user.id)
    url = f"/api/lessons/{lesson.id}/steps/step-1/exercises"
    generate = AsyncMock(side_effect=_batch("Sam"))

    with patch("app.services.lesson_steps.exercise_llm_adapter.structured_output", generate):
        first = await client.post(url, headers=headers)
        second = await client.post(url, headers=headers)

    assert first.status_code == 200
    items = first.json()["exercises"]
    assert [item["exercise_type"] for item in items] == SLOTS
    assert {item["step_id"] for item in items} == {"step-1"}
    words = next(item for item in items if item["exercise_type"] == "word_order")
    assert sorted(words["options"]) == sorted(["Sam", "walked", "to", "school"])
    assert [item["id"] for item in second.json()["exercises"]] == [item["id"] for item in items]
    assert generate.await_count == 1
    detail = await client.get(f"/api/lessons/{lesson.id}", headers=headers)
    assert [item["step_id"] for item in detail.json()["exercises"]] == ["step-1"] * len(SLOTS)


@pytest.mark.asyncio
async def test_unknown_step_and_early_homework_are_refused(client, test_user, db_session):
    user, headers = test_user
    lesson = await _step_lesson(db_session, user.id)

    unknown = await client.post(f"/api/lessons/{lesson.id}/steps/step-9/exercises", headers=headers)
    early = await client.post(f"/api/lessons/{lesson.id}/steps/homework/exercises", headers=headers)

    assert unknown.status_code == 404
    assert early.status_code == 409


@pytest.mark.asyncio
async def test_exact_word_order_needs_no_model_and_others_are_judged(
    client, test_user, db_session
):
    user, headers = test_user
    lesson = await _step_lesson(db_session, user.id)
    with patch(
        "app.services.lesson_steps.exercise_llm_adapter.structured_output",
        AsyncMock(side_effect=_batch("Sam")),
    ):
        created = await client.post(
            f"/api/lessons/{lesson.id}/steps/step-1/exercises", headers=headers
        )
    by_type = {item["exercise_type"]: item for item in created.json()["exercises"]}
    judge = AsyncMock(
        return_value=FillBlankEvaluation(is_correct=True, score=1.0, feedback="Vale.")
    )

    with patch("app.routers.lessons.evaluate_sentence", judge):
        exact = await client.post(
            f"/api/lessons/exercises/{by_type['word_order']['id']}/answer",
            headers=headers,
            json={"answer": "Sam walked to school"},
        )
        judged = await client.post(
            f"/api/lessons/exercises/{by_type['sentence_rewrite']['id']}/answer",
            headers=headers,
            json={"answer": "Sam didn't play."},
        )

    assert exact.json()["score"] == 1.0
    assert judged.json()["feedback"] == "Vale."
    assert judge.await_count == 1


def test_exercise_content_rejects_an_uncuttable_word_order():
    with pytest.raises(ValueError, match="three words"):
        ExerciseContent(type="word_order", question="Order.", correct="Go.")
