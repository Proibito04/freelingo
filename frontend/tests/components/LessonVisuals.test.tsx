import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  LessonVisuals,
  type VisualBlock,
} from '@/components/lesson/LessonVisuals'

vi.mock('next-intl', () => ({
  useTranslations: () => (key: string) => key,
}))

afterEach(cleanup)

const anatomy: VisualBlock = {
  type: 'sentence_anatomy',
  title: 'Sentence anatomy',
  forms: [
    {
      label: 'Affirmative',
      sentence: 'They had finished.',
      parts: [
        { text: 'They', role: 'subject', label: 'Subject' },
        { text: 'had', role: 'auxiliary', label: 'Auxiliary' },
        { text: 'finished.', role: 'verb', label: 'Past participle' },
      ],
      note: 'Had never changes.',
    },
    {
      label: 'Negative',
      sentence: 'They had not finished.',
      parts: [
        { text: 'They', role: 'subject', label: 'Subject' },
        { text: 'had', role: 'auxiliary', label: 'Auxiliary' },
        { text: 'not', role: 'negation', label: 'Negation' },
        { text: 'finished.', role: 'verb', label: 'Past participle' },
      ],
      note: null,
    },
  ],
}

const plain = (sentence: string) => ({
  sentence,
  segments: [{ text: sentence, role: null }],
})

function renderBlocks(blocks: VisualBlock[], onSelectText = vi.fn()) {
  render(
    <LessonVisuals
      sections={[{ heading: 'Past perfect', text: 'Earlier events.', blocks }]}
      languageCode="en-GB"
      onSelectText={onSelectText}
    />
  )
  return onSelectText
}

describe('LessonVisuals', () => {
  it('labels every sentence part and switches between forms', () => {
    renderBlocks([anatomy])

    expect(
      screen.getByRole('heading', { name: 'Past perfect' })
    ).toBeInTheDocument()
    expect(screen.getByText('Auxiliary')).toBeInTheDocument()
    expect(screen.queryByText('Negation')).not.toBeInTheDocument()
    expect(screen.getByText('Had never changes.')).toBeInTheDocument()

    const negative = screen.getByRole('button', { name: 'Negative' })
    expect(negative).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(negative)

    expect(negative).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Affirmative' })).toHaveAttribute(
      'aria-pressed',
      'false'
    )
    expect(screen.getByText('not')).toBeInTheDocument()
    expect(screen.getByText('Negation')).toBeInTheDocument()
    expect(screen.queryByText('Had never changes.')).not.toBeInTheDocument()
  })

  it('does not offer a switch for a single form', () => {
    renderBlocks([{ ...anatomy, forms: [anatomy.forms[0]] }])

    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('sends the full sentence as context when a word is selected', () => {
    const onSelectText = renderBlocks([anatomy])

    fireEvent.click(screen.getByRole('button', { name: 'Negative' }))
    fireEvent.pointerUp(screen.getByText('finished.'))

    expect(onSelectText).toHaveBeenCalledExactlyOnceWith(
      'They had not finished.'
    )
  })

  it('shows the timeline in order and marks the current moment', () => {
    renderBlocks([
      {
        type: 'timeline',
        title: 'The story',
        points: [
          {
            ...plain('The team had finished.'),
            label: 'Friday',
            caption: 'Before Monday',
            status: 'done',
            link: 'looks back',
          },
          {
            ...plain('It is Monday.'),
            label: 'Monday',
            caption: null,
            status: 'now',
            link: null,
          },
          {
            ...plain('The team was to present.'),
            label: 'Tuesday',
            caption: 'Only a plan',
            status: 'planned',
            link: 'looks forward',
          },
        ],
      },
    ])

    const moments = screen.getAllByRole('listitem')
    expect(moments.map((item) => item.querySelector('p')?.textContent)).toEqual(
      ['Friday', 'Monday', 'Tuesday']
    )
    expect(moments[1]).toHaveAttribute('aria-current', 'step')
    expect(moments[0]).not.toHaveAttribute('aria-current')
    // One label for the horizontal layout and one for the stacked layout; CSS shows only one.
    expect(screen.getAllByText('looks back')).toHaveLength(2)
    expect(within(moments[2]).getByText('looks forward')).toBeInTheDocument()
  })

  it('renders comparisons with and without a time axis', () => {
    renderBlocks([
      {
        type: 'comparison',
        title: 'Compare',
        items: [
          {
            ...plain('The meeting started.'),
            meaning: 'Same moment.',
            events: [
              { label: 'meeting', start: 3, end: 5 },
              { label: 'I arrive', start: 3, end: null },
            ],
          },
          {
            ...plain('The meeting had started.'),
            meaning: 'The meeting was first.',
            events: [],
          },
        ],
      },
    ])

    expect(screen.getByText('meeting')).toBeInTheDocument()
    expect(screen.getByText('I arrive')).toBeInTheDocument()
    expect(screen.getByText('The meeting was first.')).toBeInTheDocument()
  })

  it('names the wrong and the correct sentence without relying on colour', () => {
    renderBlocks([
      {
        type: 'common_mistake',
        title: 'Watch out',
        wrong: {
          sentence: 'It was to presented.',
          segments: [
            { text: 'It was to ', role: null },
            { text: 'presented', role: 'other' },
            { text: '.', role: null },
          ],
        },
        correct: plain('It was to present.'),
        note: null,
      },
    ])

    expect(screen.getByRole('img', { name: 'incorrect' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'correct' })).toBeInTheDocument()
    expect(screen.getByText('presented').tagName).toBe('S')
  })

  it('renders form rows with their example', () => {
    renderBlocks([
      {
        type: 'forms',
        title: 'Forms',
        groups: [
          {
            title: 'Irregular',
            rows: [
              {
                left: 'write',
                right: 'written',
                left_role: 'other',
                right_role: 'verb',
              },
            ],
            example: plain('She had written it.'),
          },
        ],
      },
    ])

    expect(screen.getByRole('listitem')).toHaveTextContent('writewritten')
    expect(screen.getByText('She had written it.')).toBeInTheDocument()
  })

  it('ignores a block type that this client does not know', () => {
    renderBlocks([{ type: 'pie_chart' } as unknown as VisualBlock, anatomy])

    expect(screen.getByText('Sentence anatomy')).toBeInTheDocument()
  })
})
