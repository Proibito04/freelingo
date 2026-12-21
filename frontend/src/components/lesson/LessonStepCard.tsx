import { TargetLanguageText } from '@/components/TargetLanguageText'
import { AudioPlayer } from '@/components/ui/AudioPlayer'
import { LessonVisuals } from '@/components/lesson/LessonVisuals'
import type { LessonStep } from '@/hooks/useLessonSteps'

/** The short explanation read right before practising it. */
export function LessonStepCard({
  step,
  label,
  examplesLabel,
  showNativeText,
  languageCode,
  studyPlanId,
  onSelectText,
}: {
  step: LessonStep
  label: string
  examplesLabel: string
  showNativeText: boolean
  languageCode: string
  studyPlanId?: number
  onSelectText: (text: string) => void
}) {
  return (
    <div className="border-fl-border bg-fl-surface border">
      <div className="border-fl-border border-b px-6 py-4">
        <span className="text-fl-label text-fl-muted-2 font-mono tracking-widest uppercase">
          {label}
        </span>
      </div>
      <div className="space-y-3 px-6 py-5">
        {step.title && (
          <TargetLanguageText
            as="h2"
            languageCode={languageCode}
            className="text-fl-fg font-semibold"
          >
            {step.title}
          </TargetLanguageText>
        )}
        {step.text && (
          <TargetLanguageText
            as="p"
            languageCode={languageCode}
            className="text-fl-muted-1 word-selectable max-w-[70ch] cursor-text select-text"
            onPointerUp={() => onSelectText(step.text!)}
          >
            {step.text}
          </TargetLanguageText>
        )}
        {showNativeText && step.native_text && (
          <p className="text-fl-muted-2 max-w-[70ch] text-base leading-relaxed">
            {step.native_text}
          </p>
        )}
        {!!step.visual_sections?.length && (
          <div className="py-2">
            <LessonVisuals
              sections={step.visual_sections}
              languageCode={languageCode}
              onSelectText={onSelectText}
            />
          </div>
        )}
        {!!step.examples?.length && (
          <div className="border-fl-border max-w-[70ch] space-y-2 border-t pt-3">
            <p className="text-fl-label text-fl-muted-3 font-mono tracking-widest uppercase">
              {examplesLabel}
            </p>
            {step.examples.map((example, index) => (
              <div key={index} className="flex items-start gap-3">
                <span className="text-fl-muted-3 mt-0.5">·</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <TargetLanguageText
                      languageCode={languageCode}
                      className="text-fl-muted-1 italic"
                    >
                      {example.sentence}
                    </TargetLanguageText>
                    <AudioPlayer
                      text={example.sentence}
                      studyPlanId={studyPlanId}
                      size="sm"
                    />
                  </div>
                  {example.note && (
                    <p className="text-fl-muted-1 mt-0.5 font-sans text-sm leading-relaxed">
                      {example.note}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
