import { TargetLanguageText } from '@/components/TargetLanguageText'
import { AudioPlayer } from '@/components/ui/AudioPlayer'

export interface LessonVocabularyItem {
  word?: string
  definition?: string
  translation?: string | null
  example?: string
  example_translation?: string | null
  note?: string | null
  reading?: string | null
}

export function LessonVocabulary({
  items,
  title,
  languageCode,
  studyPlanId,
}: {
  items: LessonVocabularyItem[]
  title: string
  languageCode: string
  studyPlanId?: number
}) {
  if (!items.length) return null
  return (
    <div className="border-fl-border bg-fl-surface border p-5">
      <p className="text-fl-label text-fl-muted-2 mb-3 font-mono tracking-widest uppercase">
        {title}
      </p>
      <div className="space-y-3">
        {items.map((item, idx) => (
          <div key={idx} className="border-fl-border border px-4 py-3">
            <div className="mb-2 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                {item.word && (
                  <TargetLanguageText
                    as="p"
                    languageCode={languageCode}
                    className="text-fl-fg font-semibold"
                    reading={item.reading}
                  >
                    {item.word}
                  </TargetLanguageText>
                )}
                {item.translation && (
                  <p className="text-fl-muted-2 mt-1 text-sm">
                    {item.translation}
                  </p>
                )}
              </div>
              {item.example && (
                <AudioPlayer
                  text={item.example}
                  studyPlanId={studyPlanId}
                  size="sm"
                />
              )}
            </div>
            {item.definition && (
              <TargetLanguageText
                as="p"
                languageCode={languageCode}
                className="text-fl-muted-1"
              >
                {item.definition}
              </TargetLanguageText>
            )}
            {item.example && (
              <div className="border-fl-border mt-3 border-t pt-3">
                <TargetLanguageText
                  as="p"
                  languageCode={languageCode}
                  className="text-fl-muted-2 italic"
                >
                  {item.example}
                </TargetLanguageText>
                {item.example_translation && (
                  <p className="text-fl-hint text-fl-muted-3 mt-1 text-sm">
                    {item.example_translation}
                  </p>
                )}
              </div>
            )}
            {item.note && (
              <p className="text-fl-hint text-fl-muted-3 mt-3 text-sm">
                {item.note}
              </p>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
