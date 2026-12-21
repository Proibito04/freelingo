"""Step-by-step grammar lessons: a skeleton from the main model, practice one step at a time."""

from __future__ import annotations

import json
from typing import Any

from app.schemas.lesson_steps import LessonOutline, exercise_batch_schema, exercise_key
from app.schemas.lessons import ExerciseContent, FillBlankEvaluation
from app.services.language_helpers import get_language_name, get_native_language_name
from app.services.lesson_generator import (
    _shuffle_answer_options,
    build_previous_lessons_summary,
    get_valid_grammar_slugs,
    hint_reveals_answer,
)
from app.services.llm_adapter import exercise_llm_adapter, llm_adapter
from app.services.prompts.common import get_language_prompt_overlay
from app.services.prompts.lesson_steps import (
    HOMEWORK_TASK,
    STEP_TASK,
    VOCABULARY_TASK,
    build_lesson_outline_prompt,
    build_sentence_eval_prompt,
    build_step_exercises_prompt,
)

VOCABULARY_STEP_ID = "vocabulary"
HOMEWORK_STEP_ID = "homework"

# The mix is decided here, not by a model, so every step really varies: recognise the form,
# complete it, build a sentence, change one, then produce it.
PRACTICE_TYPES = ["multiple_choice", "fill_blank", "word_order", "sentence_rewrite"]
# Grammar steps alternate between writing and speaking for their last exercise.
PRODUCTION_TYPES = ["free_write", "pronunciation"]
VOCABULARY_TYPES = ["multiple_choice", "fill_blank", "word_order", "free_write"]
HOMEWORK_SIZE = 10
HOMEWORK_MISTAKES_LIMIT = 8


def find_step(content: Any, step_id: str | None) -> dict | None:
    steps = content.get("steps") if isinstance(content, dict) else None
    for step in steps if isinstance(steps, list) else []:
        if isinstance(step, dict) and step.get("id") == step_id:
            return step
    return None


def _grammar_steps(content: dict) -> list[dict]:
    return [step for step in content.get("steps") or [] if step.get("kind") == "grammar"]


def _step_slots(content: dict, step: dict) -> list[str]:
    if step.get("kind") == "vocabulary":
        return list(VOCABULARY_TYPES)
    index = [item["id"] for item in _grammar_steps(content)].index(step["id"])
    return [*PRACTICE_TYPES, PRODUCTION_TYPES[index % len(PRODUCTION_TYPES)]]


def homework_slots(
    step_ids: list[str], answered: list[tuple[str, float]]
) -> list[tuple[str, str | None]]:
    """Give every concept a place in the homework and the weak ones more of it.

    Returns (exercise type, step id) pairs, concepts interleaved; the last one asks for free
    writing over the whole lesson.
    """
    weights: list[float] = []
    for step_id in step_ids:
        scores = [score for answered_id, score in answered if answered_id == step_id]
        errors = 1 - sum(scores) / len(scores) if scores else 0.0
        weights.append(errors + 0.2)

    spare = max(HOMEWORK_SIZE - 1 - len(step_ids), 0)
    shares = [spare * weight / sum(weights) for weight in weights]
    counts = [1 + int(share) for share in shares]
    leftover = spare - sum(int(share) for share in shares)
    by_remainder = sorted(range(len(shares)), key=lambda i: shares[i] % 1, reverse=True)
    for index in by_remainder[:leftover]:
        counts[index] += 1

    concepts: list[str] = []
    while any(counts):
        for index, step_id in enumerate(step_ids):
            if counts[index]:
                counts[index] -= 1
                concepts.append(step_id)

    slots: list[tuple[str, str | None]] = [
        (PRACTICE_TYPES[index % len(PRACTICE_TYPES)], step_id)
        for index, step_id in enumerate(concepts)
    ]
    slots.append(("free_write", None))
    return slots


async def generate_step_lesson(
    cefr_level: str,
    lesson_type: str,
    topic: str,
    week: int,
    day: int,
    unit_id: str = "",
    grammar_points: list[str] | None = None,
    vocabulary_set_ids: list[str] | None = None,
    target_language: str = "en-GB",
    native_language: str | None = None,
    previous_lessons: list[dict[str, Any]] | None = None,
) -> dict:
    """Write the lesson skeleton. Exercises are added step by step, when the learner gets there."""
    valid_slugs = get_valid_grammar_slugs(target_language)
    prompt = build_lesson_outline_prompt(
        cefr_level=cefr_level,
        target_language_name=get_language_name(target_language),
        native_language_name=(
            get_native_language_name(native_language) if native_language else "none"
        ),
        topic=topic,
        unit_id=unit_id or "—",
        grammar_points=", ".join(grammar_points or []) or "none specified",
        vocabulary_set_ids=", ".join(vocabulary_set_ids or []) or "general",
        week=week,
        day=day,
        valid_slugs=", ".join(sorted(valid_slugs)),
        language_prompt_overlay=get_language_prompt_overlay(target_language),
        previous_lessons_summary=build_previous_lessons_summary(previous_lessons or []),
    )
    outline = await llm_adapter.structured_output(
        [{"role": "system", "content": prompt}], LessonOutline
    )

    steps: list[dict] = [
        {"id": f"step-{index}", "kind": "grammar", **step.model_dump()}
        for index, step in enumerate(outline.steps, 1)
    ]
    if outline.vocabulary:
        steps.append({"id": VOCABULARY_STEP_ID, "kind": "vocabulary"})

    return {
        "lesson_type": lesson_type,
        "title": outline.title,
        "cefr_level": cefr_level,
        "unit_id": unit_id,
        "explanation": outline.explanation,
        "native_explanation": outline.native_explanation if native_language else None,
        "visual_sections": None,
        "steps": steps,
        "exercises": [],
        "vocabulary": [item.model_dump() for item in outline.vocabulary or []],
        "grammar_refs": [slug for slug in outline.grammar_refs if slug in valid_slugs],
    }


def _concept(step: dict) -> str:
    return "the lesson vocabulary" if step.get("kind") == "vocabulary" else step.get("focus", "")


def _used_material(content: dict) -> tuple[list[str], set[str]]:
    """Sentences the learner already met, and the exercises that must not come back."""
    sentences = [
        example.get("sentence", "")
        for step in content.get("steps") or []
        for example in step.get("examples") or []
    ]
    taken: set[str] = set()
    for item in content.get("exercises") or []:
        if not isinstance(item, dict):
            continue
        question, correct = str(item.get("question", "")), str(item.get("correct", ""))
        taken.add(exercise_key(question, correct))
        sentences.append(f"{question} → {correct}")
    return sentences, taken


async def generate_step_exercises(
    *,
    content: dict,
    step_id: str,
    cefr_level: str,
    topic: str,
    target_language: str,
    native_language: str | None,
    answered: list[dict] | None = None,
    deadline: float | None = None,
) -> list[ExerciseContent]:
    """Write the exercises of one step, or the homework, with the exercise model.

    ``answered`` holds the learner's answers so far (step_id, question, correct, answer, score)
    and only shapes the homework.
    """
    if step_id == HOMEWORK_STEP_ID:
        answered = answered or []
        steps = content.get("steps") or []
        planned = homework_slots(
            [step["id"] for step in steps],
            [(item["step_id"], item["score"]) for item in answered],
        )
        concepts = {step["id"]: _concept(step) for step in steps}
        slot_types = [kind for kind, _ in planned]
        slots = [
            f"{kind} — concept: {concepts[concept] if concept else 'everything in the lesson'}"
            for kind, concept in planned
        ]
        task = HOMEWORK_TASK
        lesson_data: dict[str, Any] = {
            "concepts": list(concepts.values()),
            "vocabulary": [item.get("word") for item in content.get("vocabulary") or []],
            "mistakes": [
                {key: item[key] for key in ("question", "correct", "answer")}
                for item in answered
                if item["score"] < 1
            ][-HOMEWORK_MISTAKES_LIMIT:],
        }
        minimum = HOMEWORK_SIZE - 2
    else:
        step = find_step(content, step_id)
        if step is None:
            raise ValueError("Unknown lesson step")
        slot_types = slots = _step_slots(content, step)
        if step.get("kind") == "vocabulary":
            task = VOCABULARY_TASK
            lesson_data = {
                "vocabulary": [
                    {"word": item.get("word"), "definition": item.get("definition")}
                    for item in content.get("vocabulary") or []
                ],
                "grammar": [_concept(item) for item in _grammar_steps(content)],
            }
        else:
            task = STEP_TASK
            lesson_data = {key: step.get(key) for key in ("focus", "text", "examples")}
        minimum = len(slots) - 1

    sentences, taken = _used_material(content)
    prompt = build_step_exercises_prompt(
        cefr_level=cefr_level,
        target_language_name=get_language_name(target_language),
        native_language_name=(
            get_native_language_name(native_language) if native_language else "none"
        ),
        topic=topic,
        lesson_data=json.dumps(lesson_data, ensure_ascii=False),
        already_used="\n".join(sentences) or "none",
        task=task,
        slots=slots,
        slot_types=slot_types,
        language_prompt_overlay=get_language_prompt_overlay(target_language),
    )
    batch = await exercise_llm_adapter.structured_output(
        [{"role": "system", "content": prompt}],
        exercise_batch_schema(slot_types, minimum, taken),
        deadline=deadline,
    )
    for exercise in batch.exercises:
        _shuffle_answer_options(exercise)
        if hint_reveals_answer(exercise.native_hint, exercise.correct):
            exercise.native_hint = None
        exercise.step_id = step_id
    return batch.exercises


async def evaluate_sentence(
    *,
    cefr_level: str,
    exercise_type: str,
    question: str,
    correct_answer: str,
    student_answer: str,
    target_language: str = "en-GB",
    native_language: str | None = None,
) -> FillBlankEvaluation:
    """Judge a sentence that differs from the expected one but may still be right."""
    prompt = build_sentence_eval_prompt(
        cefr_level=cefr_level,
        target_language_name=get_language_name(target_language),
        native_language_name=(
            get_native_language_name(native_language) if native_language else "English"
        ),
        kind=(
            "put the given words in order"
            if exercise_type == "word_order"
            else "rewrite or correct a sentence"
        ),
        task=question,
        correct_answer=correct_answer,
        student_answer=student_answer,
        language_prompt_overlay=get_language_prompt_overlay(target_language),
    )
    return await llm_adapter.structured_output(
        [{"role": "system", "content": prompt}], FillBlankEvaluation
    )
