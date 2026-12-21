"""Visual blocks that illustrate a lesson explanation.

The model returns data and the frontend draws it. Every block is validated on its own and dropped
when it is unusable: a wrong drawing must never reach the learner, and must not cost a new
generation of an otherwise valid lesson.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    computed_field,
    model_validator,
)

logger = logging.getLogger(__name__)

MAX_VISUAL_SECTIONS = 4
MAX_VISUAL_BLOCKS = 8

GrammarRole = Literal["subject", "auxiliary", "verb", "negation", "other"]
GRAMMAR_ROLES = frozenset(get_args(GrammarRole))


def _known_role(value: Any) -> Any:
    """Draw roles without a colour of their own (object, time, particle...) as plain text."""
    return value if isinstance(value, str) and value in GRAMMAR_ROLES else "other"


def _null_as_empty(value: Any) -> Any:
    return [] if value is None else value


Role = Annotated[GrammarRole, BeforeValidator(_known_role)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Sentence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Paragraph = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


def _without_spaces(value: str) -> str:
    return "".join(value.split())


class Highlight(BaseModel):
    text: Sentence
    role: Role = "other"


class SentenceSegment(BaseModel):
    text: str
    role: GrammarRole | None = None


def split_sentence(sentence: str, highlights: list[Highlight]) -> list[SentenceSegment]:
    """Cut a sentence into segments that join back into exactly the same sentence.

    A whole word is preferred over a match inside another word; the second option covers endings
    and languages written without spaces. Highlights that are not in the sentence are ignored.
    """
    taken: list[tuple[int, int, GrammarRole]] = []
    for highlight in highlights:
        escaped = re.escape(highlight.text)
        for pattern in (rf"(?<!\w){escaped}(?!\w)", escaped):
            span = next(
                (
                    match.span()
                    for match in re.finditer(pattern, sentence)
                    if all(match.end() <= start or match.start() >= end for start, end, _ in taken)
                ),
                None,
            )
            if span:
                taken.append((*span, highlight.role))
                break

    segments: list[SentenceSegment] = []
    cursor = 0
    for start, end, role in sorted(taken):
        if start > cursor:
            segments.append(SentenceSegment(text=sentence[cursor:start]))
        segments.append(SentenceSegment(text=sentence[start:end], role=role))
        cursor = end
    if cursor < len(sentence):
        segments.append(SentenceSegment(text=sentence[cursor:]))
    return segments


class HighlightedSentence(BaseModel):
    sentence: Sentence
    # Input only: the stored lesson keeps the segments computed from them.
    highlights: Annotated[list[Highlight], BeforeValidator(_null_as_empty)] = Field(
        default_factory=list, max_length=12, exclude=True
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def segments(self) -> list[SentenceSegment]:
        return split_sentence(self.sentence, self.highlights)


class SentencePart(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    role: Role
    label: Label


class SentenceForm(BaseModel):
    label: Label | None = None
    sentence: Sentence
    parts: list[SentencePart] = Field(min_length=2, max_length=10)
    note: Note | None = None

    @model_validator(mode="after")
    def parts_must_rebuild_the_sentence(self) -> Self:
        rebuilt = _without_spaces("".join(part.text for part in self.parts))
        if rebuilt != _without_spaces(self.sentence):
            raise ValueError("sentence parts must join into the exact sentence")
        return self


class SentenceAnatomyBlock(BaseModel):
    type: Literal["sentence_anatomy"]
    title: Title
    forms: list[SentenceForm] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def several_forms_need_labels(self) -> Self:
        if len(self.forms) > 1 and any(form.label is None for form in self.forms):
            raise ValueError("every form needs a label when there is more than one")
        return self


class TimelinePoint(HighlightedSentence):
    label: Label
    caption: Note | None = None
    status: Literal["done", "now", "planned"]
    link: Label | None = None


class TimelineBlock(BaseModel):
    type: Literal["timeline"]
    title: Title
    points: list[TimelinePoint] = Field(min_length=2, max_length=3)

    @model_validator(mode="after")
    def one_reference_moment(self) -> Self:
        if sum(point.status == "now" for point in self.points) != 1:
            raise ValueError("a timeline needs exactly one point with status now")
        return self


class ComparisonEvent(BaseModel):
    label: Label
    start: int = Field(ge=1, le=5)
    end: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def end_follows_start(self) -> Self:
        if self.end is not None and self.end <= self.start:
            raise ValueError("an event must end after it starts")
        return self


class ComparisonItem(HighlightedSentence):
    meaning: Note
    events: Annotated[list[ComparisonEvent], BeforeValidator(_null_as_empty)] = Field(
        default_factory=list, max_length=2
    )


class ComparisonBlock(BaseModel):
    type: Literal["comparison"]
    title: Title
    items: list[ComparisonItem] = Field(min_length=2, max_length=3)


class FormRow(BaseModel):
    left: Label
    right: Label
    left_role: Role = "other"
    right_role: Role = "verb"


class FormGroup(BaseModel):
    title: Title
    rows: list[FormRow] = Field(min_length=1, max_length=8)
    example: HighlightedSentence | None = None


class FormsBlock(BaseModel):
    type: Literal["forms"]
    title: Title
    groups: list[FormGroup] = Field(min_length=1, max_length=3)


class CommonMistakeBlock(BaseModel):
    type: Literal["common_mistake"]
    title: Title
    wrong: HighlightedSentence
    correct: HighlightedSentence
    note: Note | None = None

    @model_validator(mode="after")
    def sentences_must_differ(self) -> Self:
        if _without_spaces(self.wrong.sentence) == _without_spaces(self.correct.sentence):
            raise ValueError("the wrong and the correct sentence are the same")
        return self


VisualBlock = Annotated[
    SentenceAnatomyBlock | TimelineBlock | ComparisonBlock | FormsBlock | CommonMistakeBlock,
    Field(discriminator="type"),
]
_block_adapter: TypeAdapter[VisualBlock] = TypeAdapter(VisualBlock)


class VisualSection(BaseModel):
    heading: Title | None = None
    text: Paragraph | None = None
    blocks: list[VisualBlock] = Field(default_factory=list)


def usable_visual_sections(value: Any) -> list[VisualSection] | None:
    """Keep the valid part of the model's visual sections, or None when nothing is usable."""
    if not isinstance(value, list):
        return None

    sections: list[VisualSection] = []
    remaining_blocks = MAX_VISUAL_BLOCKS
    for raw_section in value[:MAX_VISUAL_SECTIONS]:
        if isinstance(raw_section, VisualSection):
            sections.append(raw_section)
            continue
        if not isinstance(raw_section, dict):
            continue

        raw_blocks = raw_section.get("blocks")
        blocks: list[Any] = []
        for raw_block in raw_blocks if isinstance(raw_blocks, list) else []:
            if len(blocks) >= remaining_blocks:
                break
            try:
                blocks.append(_block_adapter.validate_python(raw_block))
            except ValidationError as exc:
                # Lesson text stays out of the log: only the block type and the failing fields.
                logger.warning(
                    "Dropped an invalid lesson visual block: type=%s fields=%s",
                    str(raw_block.get("type"))[:40] if isinstance(raw_block, dict) else None,
                    [".".join(map(str, error["loc"])) for error in exc.errors()[:5]],
                )

        try:
            section = VisualSection(
                heading=raw_section.get("heading") or None,
                text=raw_section.get("text") or None,
                blocks=blocks,
            )
        except ValidationError:
            # An unusable heading or paragraph does not invalidate the drawings below it.
            section = VisualSection(blocks=blocks)
        if section.blocks or section.text:
            sections.append(section)
            remaining_blocks -= len(section.blocks)

    return sections or None
