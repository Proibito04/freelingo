"""Tests for the visual blocks that illustrate a lesson explanation."""

from __future__ import annotations

import copy
import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.lesson_visuals import (
    MAX_VISUAL_BLOCKS,
    MAX_VISUAL_SECTIONS,
    Highlight,
    split_sentence,
    usable_visual_sections,
)
from app.schemas.lessons import LessonContent
from app.services.prompts.lesson import build_lesson_generation_prompt

ANATOMY: dict[str, Any] = {
    "type": "sentence_anatomy",
    "title": "Sentence anatomy",
    "forms": [
        {
            "label": "Affirmative",
            "sentence": "They had finished the report.",
            "parts": [
                {"text": "They", "role": "subject", "label": "Subject"},
                {"text": "had", "role": "auxiliary", "label": "Auxiliary"},
                {"text": "finished", "role": "verb", "label": "Past participle"},
                {"text": "the report.", "role": "other", "label": "Object"},
            ],
            "note": "Had is the same for every subject.",
        },
        {
            "label": "Question",
            "sentence": "Had they finished the report?",
            "parts": [
                {"text": "Had", "role": "auxiliary", "label": "Auxiliary"},
                {"text": "they", "role": "subject", "label": "Subject"},
                {"text": "finished", "role": "verb", "label": "Past participle"},
                {"text": "the report?", "role": "other", "label": "Object"},
            ],
            "note": None,
        },
    ],
}
TIMELINE: dict[str, Any] = {
    "type": "timeline",
    "title": "Where are you in the story?",
    "points": [
        {
            "label": "Friday",
            "sentence": "The team had completed its research.",
            "highlights": [
                {"text": "had", "role": "auxiliary"},
                {"text": "completed", "role": "verb"},
            ],
            "caption": "Finished before Monday",
            "status": "done",
            "link": "looks back",
        },
        {
            "label": "Monday",
            "sentence": "It is Monday morning.",
            "highlights": None,
            "caption": None,
            "status": "now",
            "link": None,
        },
    ],
}
COMPARISON: dict[str, Any] = {
    "type": "comparison",
    "title": "One word changes the order",
    "items": [
        {
            "sentence": "When I arrived, the meeting started.",
            "highlights": [{"text": "started", "role": "verb"}],
            "meaning": "Same moment.",
            "events": [
                {"label": "meeting", "start": 3, "end": 5},
                {"label": "I arrive", "start": 3, "end": None},
            ],
        },
        {
            "sentence": "When I arrived, the meeting had started.",
            "highlights": [{"text": "had", "role": "auxiliary"}],
            "meaning": "The meeting was first.",
            "events": None,
        },
    ],
}
FORMS: dict[str, Any] = {
    "type": "forms",
    "title": "Choose the form",
    "groups": [
        {
            "title": "In a past story",
            "rows": [
                {
                    "left": "I, he, she, it",
                    "right": "was to",
                    "left_role": "subject",
                    "right_role": "auxiliary",
                }
            ],
            "example": None,
        }
    ],
}
MISTAKE: dict[str, Any] = {
    "type": "common_mistake",
    "title": "Watch out",
    "wrong": {
        "sentence": "The team was to presented the results.",
        "highlights": [{"text": "presented"}],
    },
    "correct": {"sentence": "The team was to present the results.", "highlights": []},
    "note": "The main verb stays in its base form.",
}


def _sections(*blocks: Any) -> list[dict[str, Any]]:
    return [{"heading": "Past perfect", "text": "Use it for earlier events.", "blocks": [*blocks]}]


def _lesson(**overrides: Any) -> dict[str, Any]:
    return {
        "lesson_type": "grammar",
        "title": "Past perfect",
        "cefr_level": "B2",
        "explanation": {"text": "Two structures.", "key_points": [], "examples": []},
        "exercises": [{"type": "fill_blank", "question": "They ___ left.", "correct": "had"}],
        **overrides,
    }


def _changed(block: dict[str, Any], *path: str | int, value: Any) -> dict[str, Any]:
    changed = copy.deepcopy(block)
    target: Any = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


def test_every_block_type_survives_a_stored_lesson_round_trip() -> None:
    lesson = LessonContent.model_validate(
        _lesson(visual_sections=_sections(ANATOMY, TIMELINE, COMPARISON, FORMS, MISTAKE))
    )

    stored = json.loads(json.dumps(lesson.model_dump()))
    [section] = stored["visual_sections"]

    assert section["heading"] == "Past perfect"
    assert [block["type"] for block in section["blocks"]] == [
        "sentence_anatomy",
        "timeline",
        "comparison",
        "forms",
        "common_mistake",
    ]
    friday = section["blocks"][1]["points"][0]
    assert "highlights" not in friday
    assert friday["segments"] == [
        {"text": "The team ", "role": None},
        {"text": "had", "role": "auxiliary"},
        {"text": " ", "role": None},
        {"text": "completed", "role": "verb"},
        {"text": " its research.", "role": None},
    ]


@pytest.mark.parametrize(
    ("highlights", "marked"),
    [
        # A whole word wins over the same letters inside an earlier word.
        ([("is", "auxiliary")], ["is"]),
        # Repeated words are marked one after the other, not twice in the same place.
        ([("is", "auxiliary"), ("is", "auxiliary")], ["is", "is"]),
        # Text that is not in the sentence is ignored.
        ([("was", "auxiliary")], []),
    ],
)
def test_split_sentence_marks_words_and_keeps_the_sentence(highlights, marked) -> None:
    sentence = "This island is what it is."

    segments = split_sentence(sentence, [Highlight(text=t, role=r) for t, r in highlights])

    assert "".join(segment.text for segment in segments) == sentence
    assert [segment.text for segment in segments if segment.role] == marked
    if marked:
        assert segments[0].text == "This island "


def test_split_sentence_supports_endings_and_languages_without_spaces() -> None:
    ending = split_sentence("She walked.", [Highlight(text="ed", role="verb")])
    japanese = split_sentence("私は本を読みません", [Highlight(text="ません", role="negation")])

    assert [segment.text for segment in ending] == ["She walk", "ed", "."]
    assert [segment.text for segment in japanese] == ["私は本を読み", "ません"]


def test_sentence_parts_may_come_without_spaces_between_them() -> None:
    block = {
        "type": "sentence_anatomy",
        "title": "文の形",
        "forms": [
            {
                "sentence": "本を読みません。",
                "parts": [
                    {"text": "本を", "role": "object", "label": "目的語"},
                    {"text": "読み", "role": "verb", "label": "動詞"},
                    {"text": "ません。", "role": "negation", "label": "否定"},
                ],
            }
        ],
    }

    sections = usable_visual_sections(_sections(block))

    assert sections is not None
    # An unknown role is drawn as plain text instead of losing the block.
    assert [part.role for part in sections[0].blocks[0].forms[0].parts] == [
        "other",
        "verb",
        "negation",
    ]


@pytest.mark.parametrize(
    "broken",
    [
        _changed(ANATOMY, "forms", 0, "sentence", value="They had not finished the report."),
        _changed(ANATOMY, "forms", 1, "label", value=None),
        _changed(TIMELINE, "points", 0, "status", value="now"),
        _changed(TIMELINE, "points", 1, "status", value="done"),
        _changed(COMPARISON, "items", 0, "events", 0, "end", value=2),
        _changed(COMPARISON, "items", 0, "events", 1, "start", value=9),
        _changed(FORMS, "groups", value=[]),
        _changed(MISTAKE, "wrong", "sentence", value=MISTAKE["correct"]["sentence"]),
        {"type": "pie_chart", "title": "Unknown"},
        {"title": "No type"},
        "not a block",
        None,
    ],
)
def test_an_invalid_block_is_dropped_without_losing_the_lesson(broken) -> None:
    lesson = LessonContent.model_validate(_lesson(visual_sections=_sections(broken, FORMS)))

    assert lesson.visual_sections is not None
    assert [block.type for block in lesson.visual_sections[0].blocks] == ["forms"]


@pytest.mark.parametrize(
    "value",
    [None, [], "text", {"blocks": []}, [None], [{"blocks": None}], [{"heading": "Only a title"}]],
)
def test_unusable_visual_sections_become_none(value) -> None:
    assert LessonContent.model_validate(_lesson(visual_sections=value)).visual_sections is None


def test_older_lessons_without_visual_sections_stay_valid() -> None:
    assert LessonContent.model_validate(_lesson()).visual_sections is None


def test_a_section_keeps_its_text_when_every_block_is_invalid() -> None:
    sections = usable_visual_sections(_sections({"type": "timeline"}))

    assert sections is not None
    assert sections[0].text == "Use it for earlier events."
    assert sections[0].blocks == []


def test_an_unusable_heading_does_not_discard_the_blocks() -> None:
    sections = usable_visual_sections([{"heading": ["wrong"], "text": None, "blocks": [FORMS]}])

    assert sections is not None
    assert sections[0].heading is None
    assert len(sections[0].blocks) == 1


def test_sections_and_blocks_are_limited() -> None:
    sections = usable_visual_sections(_sections(FORMS, FORMS, FORMS) * (MAX_VISUAL_SECTIONS + 2))

    assert sections is not None
    assert len(sections) <= MAX_VISUAL_SECTIONS
    assert sum(len(section.blocks) for section in sections) == MAX_VISUAL_BLOCKS


def test_dropped_blocks_do_not_log_lesson_text(caplog) -> None:
    broken = _changed(ANATOMY, "forms", 0, "sentence", value="A private looking sentence.")

    usable_visual_sections(_sections(broken))

    assert "sentence_anatomy" in caplog.text
    assert "private" not in caplog.text


def test_generation_prompt_describes_every_block() -> None:
    prompt = build_lesson_generation_prompt(
        cefr_level="B2",
        target_language_name="English",
        lesson_type="grammar",
        topic="past perfect",
        unit_id="b2-unit-1",
        grammar_points="past-perfect",
        vocabulary_set_ids="general",
        week=1,
        day=1,
        valid_slugs="past-perfect",
    )

    assert '"visual_sections": [' in prompt
    for block in (ANATOMY, TIMELINE, COMPARISON, FORMS, MISTAKE):
        assert f'"type": "{block["type"]}"' in prompt
    assert "{visual_section_rules}" not in prompt
    # The rules are inserted as they are: doubled braces would teach the model invalid JSON.
    assert "{{" not in prompt


@pytest.mark.asyncio
async def test_a_bad_block_does_not_trigger_a_second_generation() -> None:
    from app.services.lesson_generator import generate_lesson
    from app.services.llm_adapter import llm_adapter

    broken = _changed(ANATOMY, "forms", 0, "sentence", value="Something else.")
    raw = json.dumps(_lesson(visual_sections=_sections(broken, TIMELINE)))

    with patch.object(llm_adapter, "_call_with_retry", AsyncMock(return_value=raw)) as call:
        lesson = await generate_lesson(
            cefr_level="B2", lesson_type="grammar", topic="Past perfect", week=1, day=1
        )

    assert call.await_count == 1
    assert lesson.visual_sections is not None
    assert [block.type for block in lesson.visual_sections[0].blocks] == ["timeline"]
