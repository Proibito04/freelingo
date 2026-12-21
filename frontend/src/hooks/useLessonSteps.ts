import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react'
import { apiFetch } from '@/lib/api'
import type { VisualSection } from '@/components/lesson/LessonVisuals'

export const HOMEWORK_STEP_ID = 'homework'

export interface LessonStep {
  id: string
  kind: 'grammar' | 'vocabulary'
  title?: string
  text?: string
  native_text?: string | null
  examples?: { sentence: string; note?: string }[]
  visual_sections?: VisualSection[] | null
}

interface StepExercise {
  step_id?: string | null
  score: number | null
}

/** Steps of a step-by-step lesson; lessons generated in one piece have none. */
export function readLessonSteps(content: unknown): LessonStep[] | null {
  const steps = (content as { steps?: unknown } | null | undefined)?.steps
  return Array.isArray(steps) && steps.length > 0
    ? (steps as LessonStep[])
    : null
}

/** Index of the first unanswered exercise, or of the last one when all are done. */
export function resumeIndex(items: StepExercise[]) {
  const pending = items.findIndex((item) => item.score == null)
  return pending >= 0 ? pending : Math.max(items.length - 1, 0)
}

/** Where to continue a lesson: the first step that still has work to do. */
export function resumePosition(steps: LessonStep[], items: StepExercise[]) {
  let stepIndex = steps.findIndex((step) => {
    const stepItems = items.filter((item) => item.step_id === step.id)
    return !stepItems.length || stepItems.some((item) => item.score == null)
  })
  if (stepIndex < 0) stepIndex = steps.length - 1
  return {
    stepIndex,
    exerciseIndex: resumeIndex(
      items.filter((item) => item.step_id === steps[stepIndex].id)
    ),
  }
}

/**
 * Asks the server for the exercises of the step on screen, then of the next one, so the learner
 * rarely waits. The server stores them, so repeating a request is safe.
 */
export function useStepExercises<T extends StepExercise>({
  lessonId,
  steps,
  activeStepId,
  lessonCompleted,
  allExercises,
  setExercises,
}: {
  lessonId: string
  steps: LessonStep[] | null
  activeStepId: string | null
  lessonCompleted: boolean
  allExercises: T[]
  setExercises: Dispatch<SetStateAction<T[]>>
}) {
  const requests = useRef(new Map<string, AbortController>())
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set())

  useEffect(() => {
    const pending = requests.current
    return () => {
      pending.forEach((controller) => controller.abort())
      pending.clear()
    }
  }, [])

  const load = useCallback(
    async (stepId: string) => {
      if (requests.current.has(stepId)) return
      const controller = new AbortController()
      requests.current.set(stepId, controller)
      try {
        const res = await apiFetch(
          `/api/lessons/${lessonId}/steps/${stepId}/exercises`,
          { method: 'POST', signal: controller.signal }
        )
        if (!res.ok) throw new Error(`${res.status}`)
        const data: { exercises?: T[] } = await res.json()
        if (controller.signal.aborted) return
        const received = data.exercises
        if (!received?.length) throw new Error('empty')
        setExercises((prev) => [
          ...prev.filter((item) => item.step_id !== stepId),
          ...received,
        ])
      } catch {
        if (!controller.signal.aborted) {
          setFailed((prev) => new Set(prev).add(stepId))
        }
      } finally {
        if (requests.current.get(stepId) === controller) {
          requests.current.delete(stepId)
        }
      }
    },
    [lessonId, setExercises]
  )

  const generated = useMemo(
    () => new Set(allExercises.map((item) => item.step_id)),
    [allExercises]
  )

  useEffect(() => {
    if (!steps || !activeStepId) return
    const isHomework = activeStepId === HOMEWORK_STEP_ID
    // Rereading a finished lesson never writes new exercises; homework does.
    if (lessonCompleted && !isHomework) return
    const next = isHomework
      ? undefined
      : steps[steps.findIndex((step) => step.id === activeStepId) + 1]?.id
    const wanted = [activeStepId, next].find(
      (stepId) => stepId && !generated.has(stepId)
    )
    if (wanted && !failed.has(wanted)) load(wanted)
  }, [steps, activeStepId, lessonCompleted, generated, failed, load])

  const retry = useCallback((stepId: string) => {
    setFailed((prev) => {
      if (!prev.has(stepId)) return prev
      const next = new Set(prev)
      next.delete(stepId)
      return next
    })
  }, [])

  return { failed, retry }
}
