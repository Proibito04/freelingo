"""Structured output of step-by-step grammar lessons.

The main model writes the skeleton: what to explain and in which order. The exercises of each step
are requested separately and validated one by one, so a single bad exercise does not cost the step.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.schemas.lesson_visuals import VisualSection, usable_visual_sections
from app.schemas.lessons import ExerciseContent, LessonVocabularyItem
from app.utils.lesson_exercises import normalized_answer

MAX_GRAMMAR_STEPS = 4
MAX_STEP_EXAMPLES = 3


class LessonStepOutline(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    focus: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=1500)
    native_text: str | None = None
    examples: list[dict] = Field(default_factory=list)
    visual_sections: list[VisualSection] | None = None

    @field_validator("examples", mode="before")
    @classmethod
    def keep_usable_examples(cls, value: Any) -> list[dict]:
        examples = value if isinstance(value, list) else []
        return [
            {"sentence": item["sentence"], "note": str(item.get("note") or "")}
            for item in examples
            if isinstance(item, dict)
            and isinstance(item.get("sentence"), str)
            and item["sentence"].strip()
        ][:MAX_STEP_EXAMPLES]

    @field_validator("visual_sections", mode="before")
    @classmethod
    def keep_usable_visual_sections(cls, value: Any) -> list[VisualSection] | None:
        return usable_visual_sections(value)


class LessonOutline(BaseModel):
    title: str = Field(min_length=1)
    explanation: dict
    native_explanation: dict | None = None
    steps: list[LessonStepOutline] = Field(min_length=1)
    vocabulary: list[LessonVocabularyItem] | None = None
    grammar_refs: list[str] = Field(default_factory=list)

    @field_validator("steps", mode="before")
    @classmethod
    def limit_steps(cls, value: Any) -> Any:
        return value[:MAX_GRAMMAR_STEPS] if isinstance(value, list) else value


def exercise_key(question: str, correct: str) -> str:
    """Identify an exercise; the question alone can be a repeated instruction."""
    return f"{normalized_answer(question)}|{normalized_answer(correct)}"


def _is_solvable(exercise: ExerciseContent) -> bool:
    """Reject exercises that pass the schema but cannot teach anything."""
    if exercise.type == "multiple_choice":
        options = exercise.options or []
        return len(set(options)) == len(options)
    if exercise.type in {"word_order", "sentence_rewrite"}:
        # The finished sentence must not be readable in the task itself.
        return normalized_answer(exercise.correct) not in normalized_answer(exercise.question)
    return True


def _one_per_slot(raw: Any, slots: list[str], taken: set[str]) -> list[ExerciseContent]:
    usable: list[ExerciseContent] = []
    seen = set(taken)
    for item in raw if isinstance(raw, list) else []:
        try:
            exercise = ExerciseContent.model_validate(item)
        except ValidationError:
            continue
        key = exercise_key(exercise.question, exercise.correct)
        if key in seen or not _is_solvable(exercise):
            continue
        seen.add(key)
        usable.append(exercise)

    ordered: list[ExerciseContent] = []
    for slot in slots:
        match = next((exercise for exercise in usable if exercise.type == slot), None)
        if match is not None:
            usable.remove(match)
            ordered.append(match)
    return ordered


def exercise_batch_schema(slots: list[str], minimum: int, taken: set[str]) -> type[BaseModel]:
    """Build the response schema of one request, so structured-output retries can fill gaps."""

    class ExerciseBatch(BaseModel):
        exercises: list[ExerciseContent]

        @field_validator("exercises", mode="before")
        @classmethod
        def keep_one_usable_per_slot(cls, value: Any) -> list[ExerciseContent]:
            exercises = _one_per_slot(value, slots, taken)
            if len(exercises) < minimum:
                raise ValueError(
                    f"Only {len(exercises)} usable exercises; return one valid and new exercise "
                    f"for each of these types, in order: {', '.join(slots)}"
                )
            return exercises

    return ExerciseBatch
