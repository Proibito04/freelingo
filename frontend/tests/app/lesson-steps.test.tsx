import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import LessonPage from '@/app/(app)/lesson/[id]/page'
import { useAuthStore, type User } from '@/store/auth'
import { useLanguageStore } from '@/store/language'
import { useConfigStore } from '@/store/config'
import { getLanguageByCode } from '@/lib/target-languages'

const mocks = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock('@/lib/api', () => ({ apiFetch: mocks.apiFetch }))
vi.mock('next-intl', () => ({
  useTranslations: () => (key: string) => key,
  useLocale: () => 'en',
}))
vi.mock('next/navigation', () => ({
  useParams: () => ({ id: '1' }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/lesson/1',
  useSearchParams: () => new URLSearchParams(),
}))
vi.mock('@/data/grammar', () => ({ getGrammarTopics: async () => [] }))
vi.mock('@/components/lesson/LessonVoicePracticeButton', () => ({
  LessonVoicePracticeButton: () => null,
}))

const user = {
  id: 1,
  username: 'learner',
  displayName: 'Learner',
  role: 'user',
  conversation_max_duration: 300,
  conversation_inactivity_timeout: 30,
} satisfies User

function exercise(id: number, stepId: string, question: string) {
  return {
    id,
    step_id: stepId,
    exercise_type: 'word_order',
    question,
    options: ['walked', 'I', 'home'],
    correct_answer: 'I walked home',
    score: null,
    user_answer: null,
    feedback: null,
    explanation: null,
    corrections: null,
    native_explanation: null,
    native_hint: null,
  }
}

const detail = {
  lesson: {
    id: 1,
    study_plan_id: 42,
    title: 'Past simple',
    lesson_type: 'grammar',
    cefr_level: 'B1',
    content: {
      steps: [
        {
          id: 'step-1',
          kind: 'grammar',
          title: 'Affirmative',
          text: 'Add -ed.',
        },
        {
          id: 'step-2',
          kind: 'grammar',
          title: 'Negative',
          text: 'Use did not.',
        },
      ],
    },
    is_completed: false,
  },
  exercises: [],
  target_language: 'en-GB',
}

const json = (data: unknown) => new Response(JSON.stringify(data))

const requested = () =>
  mocks.apiFetch.mock.calls
    .map(([url]) => String(url))
    .filter((url) => url.includes('/steps/'))

async function click(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name }))
  })
}

beforeEach(() => {
  mocks.apiFetch.mockReset().mockImplementation((url: string) => {
    if (url === '/api/lessons/1') return Promise.resolve(json(detail))
    if (url.endsWith('/steps/step-1/exercises'))
      return Promise.resolve(
        json({ exercises: [exercise(10, 'step-1', 'First task')] })
      )
    if (url.endsWith('/steps/step-2/exercises'))
      return Promise.resolve(
        json({ exercises: [exercise(20, 'step-2', 'Second task')] })
      )
    if (url.endsWith('/answer'))
      return Promise.resolve(json({ score: 1, feedback: 'Well done' }))
    return Promise.resolve(json({}))
  })
  useAuthStore.setState({ user, sessionVersion: 1, accessToken: 'token' })
  useLanguageStore.setState({
    activeLanguage: getLanguageByCode('en-GB') ?? null,
  })
  useConfigStore.setState({ stripeEnabled: false })
})

afterEach(cleanup)

describe('step-by-step lesson', () => {
  it('teaches one step, practises it, then moves to the next', async () => {
    await act(async () => {
      render(<LessonPage />)
    })

    expect(screen.getByText('Add -ed.')).toBeDefined()
    expect(screen.queryByText('Use did not.')).toBeNull()
    expect(screen.getByText('First task')).toBeDefined()
    // The next step is written ahead, once.
    expect(requested()).toEqual([
      '/api/lessons/1/steps/step-1/exercises',
      '/api/lessons/1/steps/step-2/exercises',
    ])

    await click('I')
    await click('walked')
    expect(
      screen.getByRole('button', { name: 'submitAnswer' })
    ).toHaveProperty('disabled', true)
    await click('home')
    await click('submitAnswer')
    await click(/nextStep/)

    expect(screen.getByText('Use did not.')).toBeDefined()
    expect(screen.getByText('Second task')).toBeDefined()
  })
})
