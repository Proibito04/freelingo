'use client'

import { useState } from 'react'
import { TargetLanguageText } from '@/components/TargetLanguageText'

/** Build a sentence by tapping its words in order; tap a placed word to take it back. */
export function WordOrderInput({
  tokens,
  joiner,
  languageCode,
  disabled,
  placeholder,
  onChange,
}: {
  tokens: string[]
  joiner: string
  languageCode: string
  disabled: boolean
  placeholder: string
  onChange: (sentence: string) => void
}) {
  // Positions, not words: a sentence can use the same word twice.
  const [picked, setPicked] = useState<number[]>([])

  function update(next: number[]) {
    setPicked(next)
    onChange(next.map((index) => tokens[index]).join(joiner))
  }

  const word = (index: number, onClick: () => void) => (
    <button
      key={index}
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="fl-btn-secondary"
    >
      <TargetLanguageText languageCode={languageCode}>
        {tokens[index]}
      </TargetLanguageText>
    </button>
  )

  return (
    <div className="space-y-3">
      <div
        aria-live="polite"
        className="border-fl-border bg-fl-bg flex min-h-[68px] flex-wrap items-center gap-2 border px-3 py-3"
      >
        {picked.length === 0 ? (
          <span className="text-fl-muted-3 text-sm">{placeholder}</span>
        ) : (
          picked.map((index) =>
            word(index, () => update(picked.filter((item) => item !== index)))
          )
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {tokens.map((_, index) =>
          picked.includes(index)
            ? null
            : word(index, () => update([...picked, index]))
        )}
      </div>
    </div>
  )
}
