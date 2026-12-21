'use client'

import { Fragment, useId, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowRight, ArrowUp, Check, X } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { TargetLanguageText } from '@/components/TargetLanguageText'

// ---------------------------------------------------------------------------
// Data validated by backend/app/schemas/lesson_visuals.py
// ---------------------------------------------------------------------------

type GrammarRole = 'subject' | 'auxiliary' | 'verb' | 'negation' | 'other'

interface Sentence {
  sentence: string
  segments: { text: string; role: GrammarRole | null }[]
}

interface SentenceAnatomyBlock {
  type: 'sentence_anatomy'
  title: string
  forms: {
    label: string | null
    sentence: string
    parts: { text: string; role: GrammarRole; label: string }[]
    note: string | null
  }[]
}

interface TimelinePoint extends Sentence {
  label: string
  caption: string | null
  status: 'done' | 'now' | 'planned'
  link: string | null
}

interface TimelineBlock {
  type: 'timeline'
  title: string
  points: TimelinePoint[]
}

interface ComparisonEvent {
  label: string
  start: number
  end: number | null
}

interface ComparisonBlock {
  type: 'comparison'
  title: string
  items: (Sentence & { meaning: string; events: ComparisonEvent[] })[]
}

interface FormsBlock {
  type: 'forms'
  title: string
  groups: {
    title: string
    rows: {
      left: string
      right: string
      left_role: GrammarRole
      right_role: GrammarRole
    }[]
    example: Sentence | null
  }[]
}

interface CommonMistakeBlock {
  type: 'common_mistake'
  title: string
  wrong: Sentence
  correct: Sentence
  note: string | null
}

export type VisualBlock =
  | SentenceAnatomyBlock
  | TimelineBlock
  | ComparisonBlock
  | FormsBlock
  | CommonMistakeBlock

export interface VisualSection {
  heading: string | null
  text: string | null
  blocks: VisualBlock[]
}

// ---------------------------------------------------------------------------
// Shared pieces
// ---------------------------------------------------------------------------

const ROLE_MARK: Record<GrammarRole, string> = {
  subject: 'bg-fl-role-subject-bg text-fl-role-subject font-semibold',
  auxiliary: 'bg-fl-role-auxiliary-bg text-fl-role-auxiliary font-semibold',
  verb: 'bg-fl-role-verb-bg text-fl-role-verb font-semibold',
  negation: 'bg-fl-role-negation-bg text-fl-role-negation font-semibold',
  other: 'text-fl-fg font-medium',
}

const ROLE_LABEL: Record<GrammarRole, string> = {
  subject: 'text-fl-role-subject',
  auxiliary: 'text-fl-role-auxiliary',
  verb: 'text-fl-role-verb',
  negation: 'text-fl-role-negation',
  other: 'text-fl-muted-1',
}

interface BlockContext {
  languageCode?: string | null
  /** Called after the learner selects text, with the sentence that contains it. */
  onSelectText: (sentence: string) => void
}

function BlockFrame({
  title,
  titleId,
  action,
  languageCode,
  children,
}: {
  title: string
  titleId?: string
  action?: ReactNode
  languageCode?: string | null
  children: ReactNode
}) {
  return (
    <figure className="border-fl-border bg-fl-bg @container space-y-4 border p-4 sm:p-5">
      <figcaption className="flex flex-wrap items-center justify-between gap-3">
        <TargetLanguageText
          id={titleId}
          languageCode={languageCode}
          className="text-fl-muted-1 text-xs font-medium tracking-widest uppercase"
        >
          {title}
        </TargetLanguageText>
        {action}
      </figcaption>
      {children}
    </figure>
  )
}

function Note({
  children,
  languageCode,
}: {
  children: ReactNode
  languageCode?: string | null
}) {
  return (
    <TargetLanguageText
      as="p"
      languageCode={languageCode}
      className="text-fl-muted-1 text-sm"
    >
      {children}
    </TargetLanguageText>
  )
}

function SentenceText({
  value,
  wrong = false,
  className = 'text-fl-fg text-base',
  languageCode,
  onSelectText,
}: BlockContext & { value: Sentence; wrong?: boolean; className?: string }) {
  return (
    <TargetLanguageText
      as="p"
      languageCode={languageCode}
      className={`word-selectable cursor-text select-text ${className}`}
      onPointerUp={() => onSelectText(value.sentence)}
    >
      {value.segments.map((segment, index) => {
        if (!segment.role)
          return <Fragment key={index}>{segment.text}</Fragment>
        if (wrong) {
          return (
            <s
              key={index}
              className="text-fl-role-negation font-medium decoration-2"
            >
              {segment.text}
            </s>
          )
        }
        return (
          <span
            key={index}
            className={
              segment.role === 'other'
                ? undefined
                : `box-decoration-clone px-1 py-px ${ROLE_MARK[segment.role]}`
            }
          >
            {segment.text}
          </span>
        )
      })}
    </TargetLanguageText>
  )
}

/** Horizontal time axis with an arrow at the end. */
function Axis({ className }: { className: string }) {
  return (
    <span
      aria-hidden="true"
      className={`bg-fl-fg absolute right-2 left-0 h-0.5 ${className}`}
    >
      <span className="border-l-fl-fg absolute top-1/2 -right-2 -translate-y-1/2 border-y-[6px] border-l-[10px] border-y-transparent" />
    </span>
  )
}

// ---------------------------------------------------------------------------
// Blocks
// ---------------------------------------------------------------------------

function SentenceAnatomy({
  block,
  languageCode,
  onSelectText,
}: BlockContext & { block: SentenceAnatomyBlock }) {
  const titleId = useId()
  const [selected, setSelected] = useState(0)
  const form = block.forms[selected] ?? block.forms[0]
  if (!form) return null

  return (
    <BlockFrame
      title={block.title}
      titleId={titleId}
      languageCode={languageCode}
      action={
        block.forms.length > 1 && (
          <div
            role="group"
            aria-labelledby={titleId}
            className="border-fl-border-2 flex flex-wrap border"
          >
            {block.forms.map((item, index) => {
              const active = index === selected
              return (
                <button
                  key={index}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelected(index)}
                  className={`inline-flex min-h-11 flex-auto items-center justify-center gap-1.5 px-1.5 text-sm transition-colors motion-reduce:transition-none @md:px-3 ${
                    active
                      ? 'bg-fl-fg text-fl-bg font-semibold'
                      : 'text-fl-muted-1 hover:text-fl-fg font-medium'
                  }`}
                >
                  {active && <Check aria-hidden="true" className="size-4" />}
                  <span lang={languageCode ?? undefined}>{item.label}</span>
                </button>
              )
            })}
          </div>
        )
      }
    >
      <div className="flex flex-wrap gap-x-1.5 gap-y-3.5">
        {form.parts.map((part, index) => (
          <span
            key={index}
            className="flex min-w-0 flex-col items-center gap-1.5"
          >
            <TargetLanguageText
              languageCode={languageCode}
              className={`word-selectable cursor-text py-1.5 text-xl leading-7 wrap-anywhere select-text ${
                part.role === 'other' ? 'px-1' : 'px-2.5'
              } ${ROLE_MARK[part.role]}`}
              onPointerUp={() => onSelectText(form.sentence)}
            >
              {part.text}
            </TargetLanguageText>
            <TargetLanguageText
              languageCode={languageCode}
              className={`text-center text-xs font-medium ${ROLE_LABEL[part.role]}`}
            >
              {part.label}
            </TargetLanguageText>
          </span>
        ))}
      </div>
      {form.note && <Note languageCode={languageCode}>{form.note}</Note>}
    </BlockFrame>
  )
}

const TIMELINE_COLUMNS: Record<number, string> = {
  2: '@md:grid-cols-2',
  3: '@md:grid-cols-3',
}

const MOMENT_MARK: Record<TimelinePoint['status'], string> = {
  done: 'bg-fl-fg size-[18px] rounded-full',
  now: 'bg-fl-accent',
  planned:
    'border-fl-fg bg-fl-bg size-[18px] rounded-full border-2 border-dashed',
}

/** Left to right when there is room for the sentences, top to bottom otherwise. */
function Timeline({
  block,
  languageCode,
  onSelectText,
}: BlockContext & { block: TimelineBlock }) {
  const { points } = block
  const now = points.findIndex((point) => point.status === 'now')
  const column = 100 / points.length
  const center = (index: number) => (index + 0.5) * column
  // Only neighbouring moments get an arrow, so arrows never cross.
  const linkOf = (index: number) =>
    Math.abs(index - now) === 1 ? points[index].link : null
  const hasLinks = points.some((_, index) => linkOf(index))

  return (
    <BlockFrame title={block.title} languageCode={languageCode}>
      <div className={`relative hidden @md:block ${hasLinks ? 'h-24' : 'h-8'}`}>
        {points.map((_, index) => {
          const link = linkOf(index)
          if (!link) return null
          const back = index < now
          return (
            <div
              key={index}
              className="absolute top-0"
              style={{
                left: `${center(back ? index : now)}%`,
                width: `${column}%`,
              }}
            >
              <TargetLanguageText
                languageCode={languageCode}
                className="text-fl-accent block truncate px-1 text-center text-xs leading-5 font-semibold"
              >
                {link}
              </TargetLanguageText>
              <div
                aria-hidden="true"
                className="border-fl-accent relative mt-1 h-8 rounded-[50%_50%_0_0/100%_100%_0_0] border-2 border-b-0 border-dashed"
              >
                <span
                  className={`border-t-fl-accent absolute -bottom-1.5 border-x-[5px] border-t-8 border-x-transparent ${
                    back ? '-left-1.5' : '-right-1.5'
                  }`}
                />
              </div>
            </div>
          )
        })}
        <Axis className="bottom-[15px]" />
        {points.map((point, index) => (
          <span
            key={index}
            aria-hidden="true"
            className={`absolute -translate-x-1/2 ${MOMENT_MARK[point.status]} ${
              point.status === 'now' ? 'bottom-0.5 h-7 w-1.5' : 'bottom-[7px]'
            }`}
            style={{ left: `${center(index)}%` }}
          />
        ))}
      </div>
      <ol className={`grid gap-x-3 ${TIMELINE_COLUMNS[points.length] ?? ''}`}>
        {points.map((point, index) => {
          const link = linkOf(index)
          const LinkArrow = index < now ? ArrowUp : ArrowDown
          return (
            <li
              key={index}
              aria-current={point.status === 'now' ? 'step' : undefined}
              className="relative min-w-0 space-y-1.5 pb-5 pl-8 wrap-break-word last:pb-0 @md:p-0 @md:text-center"
            >
              {index < points.length - 1 && (
                <span
                  aria-hidden="true"
                  className="bg-fl-fg absolute top-2.5 -bottom-2.5 left-2 w-0.5 @md:hidden"
                />
              )}
              <span
                aria-hidden="true"
                className={`absolute left-0 @md:hidden ${MOMENT_MARK[point.status]} ${
                  point.status === 'now' ? 'top-2 h-1.5 w-[18px]' : 'top-0.5'
                }`}
              />
              <div className="flex flex-wrap items-center gap-x-2.5 @md:justify-center">
                <TargetLanguageText
                  as="p"
                  languageCode={languageCode}
                  className="text-fl-fg text-sm font-bold"
                >
                  {point.label}
                </TargetLanguageText>
                {link && (
                  <span className="text-fl-accent inline-flex items-center gap-1 @md:hidden">
                    <LinkArrow aria-hidden="true" className="size-3.5" />
                    <TargetLanguageText
                      languageCode={languageCode}
                      className="text-xs font-semibold"
                    >
                      {link}
                    </TargetLanguageText>
                  </span>
                )}
              </div>
              <SentenceText
                value={point}
                languageCode={languageCode}
                onSelectText={onSelectText}
              />
              {point.caption && (
                <Note languageCode={languageCode}>{point.caption}</Note>
              )}
            </li>
          )
        })}
      </ol>
    </BlockFrame>
  )
}

/** Position of a 1-5 moment on the axis, as a percentage. */
const moment = (value: number) => 10 + (value - 1) * 20

function EventLabel({
  event,
  languageCode,
  className,
}: {
  event: ComparisonEvent
  languageCode?: string | null
  className: string
}) {
  // The label hangs from its moment: the closer to an end, the more it leans inwards.
  return (
    <TargetLanguageText
      as="p"
      languageCode={languageCode}
      className={`w-fit max-w-[70%] text-xs font-semibold ${className}`}
      style={{
        marginLeft: `${moment(event.start)}%`,
        transform: `translateX(-${(event.start - 1) * 25}%)`,
      }}
    >
      {event.label}
    </TargetLanguageText>
  )
}

function EventAxis({
  events,
  languageCode,
}: {
  events: ComparisonEvent[]
  languageCode?: string | null
}) {
  const [above, below] = events
  if (!above) return null
  return (
    <div className="space-y-1">
      <EventLabel
        event={above}
        languageCode={languageCode}
        className="text-fl-accent"
      />
      <div aria-hidden="true" className="relative h-6">
        {events.map((event, index) =>
          event.end ? (
            <span
              key={index}
              className="bg-fl-role-auxiliary-bg border-fl-accent absolute bottom-[11px] h-3.5 border-l-[3px]"
              style={{
                left: `${moment(event.start)}%`,
                width: `${moment(event.end) - moment(event.start)}%`,
              }}
            />
          ) : null
        )}
        <Axis className="bottom-2.5" />
        {events.map((event, index) =>
          event.end ? null : (
            <span
              key={index}
              className="bg-fl-fg absolute bottom-1 size-3.5 -translate-x-1/2 rounded-full"
              style={{ left: `${moment(event.start)}%` }}
            />
          )
        )}
      </div>
      {below && (
        <EventLabel
          event={below}
          languageCode={languageCode}
          className="text-fl-fg"
        />
      )}
    </div>
  )
}

function Comparison({
  block,
  languageCode,
  onSelectText,
}: BlockContext & { block: ComparisonBlock }) {
  return (
    <BlockFrame title={block.title} languageCode={languageCode}>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,15.5rem),1fr))] gap-3">
        {block.items.map((item, index) => (
          <div
            key={index}
            className="border-fl-border bg-fl-surface space-y-3 border p-4"
          >
            <SentenceText
              value={item}
              languageCode={languageCode}
              onSelectText={onSelectText}
              className="text-fl-fg text-base font-medium"
            />
            <EventAxis events={item.events} languageCode={languageCode} />
            <Note languageCode={languageCode}>{item.meaning}</Note>
          </div>
        ))}
      </div>
    </BlockFrame>
  )
}

function Forms({
  block,
  languageCode,
  onSelectText,
}: BlockContext & { block: FormsBlock }) {
  return (
    <BlockFrame title={block.title} languageCode={languageCode}>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-x-8 gap-y-5">
        {block.groups.map((group, groupIndex) => (
          <div key={groupIndex} className="min-w-0">
            <TargetLanguageText
              as="p"
              languageCode={languageCode}
              className="text-fl-fg pb-2 text-sm font-bold"
            >
              {group.title}
            </TargetLanguageText>
            <ul>
              {group.rows.map((row, index) => (
                <li
                  key={index}
                  className={`border-fl-border flex flex-wrap items-center gap-x-3 gap-y-1 border-t py-2 wrap-break-word ${
                    row.left_role === 'other' ? '' : 'justify-between'
                  }`}
                >
                  <TargetLanguageText
                    languageCode={languageCode}
                    className={`text-base ${ROLE_MARK[row.left_role]} ${
                      row.left_role === 'other' ? 'min-w-20' : 'px-1'
                    }`}
                  >
                    {row.left}
                  </TargetLanguageText>
                  {row.left_role === 'other' && (
                    <ArrowRight
                      aria-hidden="true"
                      className="text-fl-muted-1 size-4 shrink-0"
                    />
                  )}
                  <TargetLanguageText
                    languageCode={languageCode}
                    className={`word-selectable min-w-0 cursor-text px-1 text-base select-text ${ROLE_MARK[row.right_role]}`}
                    onPointerUp={() =>
                      onSelectText(
                        group.example?.sentence ?? `${row.left} ${row.right}`
                      )
                    }
                  >
                    {row.right}
                  </TargetLanguageText>
                </li>
              ))}
            </ul>
            {group.example && (
              <div className="border-fl-border border-t pt-2.5">
                <SentenceText
                  value={group.example}
                  languageCode={languageCode}
                  onSelectText={onSelectText}
                />
              </div>
            )}
          </div>
        ))}
      </div>
    </BlockFrame>
  )
}

function CommonMistake({
  block,
  languageCode,
  onSelectText,
}: BlockContext & { block: CommonMistakeBlock }) {
  const t = useTranslations('lesson')
  return (
    <BlockFrame title={block.title} languageCode={languageCode}>
      <div className="space-y-2.5">
        <div className="flex gap-2.5">
          <X
            role="img"
            aria-label={t('incorrect')}
            className="text-fl-role-negation mt-1 size-5 shrink-0"
          />
          <SentenceText
            wrong
            value={block.wrong}
            languageCode={languageCode}
            onSelectText={onSelectText}
          />
        </div>
        <div className="flex gap-2.5">
          <Check
            role="img"
            aria-label={t('correct')}
            className="text-fl-success mt-1 size-5 shrink-0"
          />
          <SentenceText
            value={block.correct}
            languageCode={languageCode}
            onSelectText={onSelectText}
          />
        </div>
      </div>
      {block.note && <Note languageCode={languageCode}>{block.note}</Note>}
    </BlockFrame>
  )
}

function Block({ block, ...context }: BlockContext & { block: VisualBlock }) {
  switch (block.type) {
    case 'sentence_anatomy':
      return <SentenceAnatomy block={block} {...context} />
    case 'timeline':
      return <Timeline block={block} {...context} />
    case 'comparison':
      return <Comparison block={block} {...context} />
    case 'forms':
      return <Forms block={block} {...context} />
    case 'common_mistake':
      return <CommonMistake block={block} {...context} />
    default:
      // A newer backend may know blocks that this client does not.
      return null
  }
}

export function LessonVisuals({
  sections,
  ...context
}: BlockContext & { sections: VisualSection[] }) {
  return (
    <div className="space-y-6">
      {sections.map((section, sectionIndex) => (
        <section
          key={sectionIndex}
          className={
            section.heading
              ? 'border-fl-border space-y-3.5 border-t pt-5'
              : 'space-y-3.5'
          }
        >
          {(section.heading || section.text) && (
            <div className="max-w-[70ch] space-y-1">
              {section.heading && (
                <TargetLanguageText
                  as="h2"
                  languageCode={context.languageCode}
                  className="text-fl-fg text-lg font-bold"
                >
                  {section.heading}
                </TargetLanguageText>
              )}
              {section.text && (
                <TargetLanguageText
                  as="p"
                  languageCode={context.languageCode}
                  className="text-fl-muted-1 word-selectable cursor-text select-text"
                  onPointerUp={() => context.onSelectText(section.text ?? '')}
                >
                  {section.text}
                </TargetLanguageText>
              )}
            </div>
          )}
          {section.blocks.map((block, index) => (
            <Block key={index} block={block} {...context} />
          ))}
        </section>
      ))}
    </div>
  )
}
