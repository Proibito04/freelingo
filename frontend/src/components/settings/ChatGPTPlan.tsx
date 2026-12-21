'use client'

import Link from 'next/link'
import { useTranslations } from 'next-intl'
import { useEffect, useRef, useState } from 'react'
import { apiFetch } from '@/lib/api'
import { useAuthStore } from '@/store/auth'
import {
  Modal,
  ModalClose,
  ModalDescription,
  ModalTitle,
} from '@/components/ui/modal'

interface Plan {
  accounts: { id: string; email: string; needs_consent: boolean }[]
  active: string | null
  problem: 'limit' | 'reconnect' | 'restricted' | 'consent' | null
  model: string | null
  chosen_model?: string | null
  effort?: string | null
  welcome?: boolean
  revoked?: boolean
}

const settingsHref = '/settings/account#chatgpt'
const usageHref = 'https://chatgpt.com/settings/usage'
const efforts = ['low', 'medium', 'high'] as const
const selectClass =
  'border-fl-border bg-fl-bg text-fl-fg min-h-11 max-w-full border px-3 text-sm'

export function ChatGPTPlan({ compact = false }: { compact?: boolean }) {
  const t = useTranslations('chatgpt')
  const common = useTranslations('common')
  const [plan, setPlan] = useState<Plan | null>(null)
  const [selected, setSelected] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<
    'failed' | 'denied' | 'revocation' | 'origin' | null
  >(null)
  const [welcome, setWelcome] = useState(false)
  const [catalog, setCatalog] = useState<{
    account: string
    models: { slug: string; name: string }[]
  } | null>(null)
  const request = useRef<{ controller: AbortController; read: boolean } | null>(
    null
  )

  async function send(
    action:
      | 'status'
      | 'authorize'
      | 'complete'
      | 'disconnect'
      | 'resume'
      | 'preferences',
    value?: string,
    preferences?: { model: string | null; effort: string | null }
  ) {
    const read = action === 'status'
    if (request.current) {
      if (read || !request.current.read) return
      // A background status check must not swallow a click or a callback.
      request.current.controller.abort()
    }
    const controller = new AbortController()
    request.current = { controller, read }
    const { sessionVersion, user } = useAuthStore.getState()
    const current = () =>
      !controller.signal.aborted &&
      useAuthStore.getState().sessionVersion === sessionVersion &&
      useAuthStore.getState().user?.id === user?.id
    if (!read) {
      setBusy(true)
      setError(null)
    }
    const body =
      action === 'authorize'
        ? { origin: window.location.origin, account_id: value || null }
        : action === 'complete'
          ? { ticket: value }
          : preferences
    try {
      const suffix = read || action === 'disconnect' ? '' : `/${action}`
      const response = await apiFetch(`/api/chatgpt${suffix}`, {
        method: read
          ? 'GET'
          : action === 'disconnect'
            ? 'DELETE'
            : action === 'preferences'
              ? 'PUT'
              : 'POST',
        cache: 'no-store',
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(45_000),
        ]),
        ...(body && {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }),
      })
      const data = await response.json()
      if (!current()) return
      if (!response.ok) {
        setError(data.detail === 'origin' ? 'origin' : 'failed')
        return
      }
      if (action === 'authorize' || (action === 'complete' && data.url)) {
        const url = new URL(data.url)
        if (url.origin !== 'https://auth.openai.com') throw new Error()
        window.location.assign(url.href)
        return
      }
      setPlan(data)
      if (data.revoked === false) setError('revocation')
      if (data.welcome) setWelcome(true)
    } catch {
      if (current()) setError('failed')
    } finally {
      if (current()) setBusy(false)
      if (request.current?.controller === controller) request.current = null
    }
  }

  useEffect(() => {
    let disposed = false
    // Start once after hydration, including when React replays the mount effect.
    void Promise.resolve().then(() => {
      if (disposed) return
      const hash = window.location.hash
      if (!compact && hash.startsWith('#chatgpt=')) {
        const ticket = hash.slice('#chatgpt='.length)
        window.history.replaceState(window.history.state, '', settingsHref)
        if (/^[A-Za-z0-9_-]{43}$/.test(ticket)) {
          void send('complete', ticket)
          return
        }
        setError(ticket === 'denied' ? 'denied' : 'failed')
      }
      void send('status')
    })
    const refresh = () => {
      if (document.visibilityState === 'visible') void send('status')
    }
    window.addEventListener('focus', refresh)
    const timer = compact ? window.setInterval(refresh, 30_000) : undefined
    return () => {
      disposed = true
      request.current?.controller.abort()
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [compact])

  const usable = !compact && !plan?.problem ? plan?.active : null

  useEffect(() => {
    if (!usable) return
    const controller = new AbortController()
    const { sessionVersion } = useAuthStore.getState()
    void (async () => {
      try {
        const response = await apiFetch('/api/chatgpt/models', {
          cache: 'no-store',
          signal: controller.signal,
        })
        if (!response.ok) return
        const { models } = await response.json()
        if (
          !controller.signal.aborted &&
          useAuthStore.getState().sessionVersion === sessionVersion
        )
          setCatalog({ account: usable, models })
      } catch {
        // The list is optional: the current model keeps working without it.
      }
    })()
    return () => controller.abort()
  }, [usable])

  const active = plan?.accounts.find((account) => account.id === plan.active)
  const models = catalog && catalog.account === usable ? catalog.models : null
  const accountId = selected ?? plan?.accounts[0]?.id ?? ''
  const usage = (
    <a
      href={usageHref}
      className={
        plan?.problem === 'limit'
          ? 'fl-btn-primary fl-btn-compact'
          : 'fl-btn-text fl-btn-compact'
      }
      target="_blank"
      rel="noreferrer"
    >
      {t('manage')}
    </a>
  )

  if (compact) {
    if (!plan && !error) return null
    return (
      <div className="border-fl-border bg-fl-surface text-fl-muted-1 flex shrink-0 flex-wrap items-center gap-x-3 border-b px-4 py-1 text-sm">
        <Link className="fl-btn-text fl-btn-compact" href={settingsHref}>
          {plan?.problem ? t(plan.problem) : active ? t('using') : t('connect')}
        </Link>
        {active && usage}
      </div>
    )
  }

  return (
    <section
      id="chatgpt"
      aria-label="ChatGPT"
      className="border-fl-border bg-fl-surface space-y-3 border p-6"
    >
      <h2 className="text-fl-fg text-base font-semibold">
        {active && !plan?.problem ? t('using') : 'ChatGPT'}
      </h2>
      <p className="text-fl-muted-1 text-sm">{t('description')}</p>
      {active && (
        <p className="text-fl-fg text-sm break-all">
          {active.email || 'ChatGPT'} · {active.id.slice(0, 6)}
          {plan?.model && <span className="font-code"> · {plan.model}</span>}
        </p>
      )}
      {plan?.problem && (
        <p role="alert" className="text-fl-error-fg text-sm">
          {t(plan.problem)}
        </p>
      )}
      {error && (
        <p role="alert" className="text-fl-error-fg text-sm">
          {error === 'failed' ? common('errorMessage') : t(error)}
        </p>
      )}
      {!plan && !error && <p role="status">{common('loading')}</p>}
      {usable && models && (
        <div className="text-fl-muted-1 flex flex-wrap gap-3 text-sm">
          <label className="flex max-w-full flex-col gap-1">
            {t('model')}
            <select
              className={selectClass}
              disabled={busy}
              value={plan?.chosen_model ?? ''}
              onChange={(event) =>
                void send('preferences', undefined, {
                  model: event.target.value || null,
                  effort: plan?.effort ?? null,
                })
              }
            >
              <option value="">{t('default')}</option>
              {models.map((model) => (
                <option key={model.slug} value={model.slug}>
                  {model.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex max-w-full flex-col gap-1">
            {t('effort')}
            <select
              className={selectClass}
              disabled={busy}
              value={plan?.effort ?? ''}
              onChange={(event) =>
                void send('preferences', undefined, {
                  model: plan?.chosen_model ?? null,
                  effort: event.target.value || null,
                })
              }
            >
              <option value="">{t('default')}</option>
              {efforts.map((effort) => (
                <option key={effort} value={effort}>
                  {t(effort)}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {error === 'failed' ? (
          <button
            type="button"
            className="fl-btn-secondary"
            disabled={busy}
            onClick={() => {
              setError(null)
              void send('status')
            }}
          >
            {common('retry')}
          </button>
        ) : plan && !active ? (
          <>
            {plan.accounts.length > 0 && (
              <select
                className={selectClass}
                aria-label="ChatGPT"
                disabled={busy}
                value={accountId}
                onChange={(event) => setSelected(event.target.value)}
              >
                {plan.accounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.email || 'ChatGPT'} · {account.id.slice(0, 6)}
                  </option>
                ))}
                <option value="">{t('another')}</option>
              </select>
            )}
            <button
              type="button"
              className="fl-btn-primary"
              disabled={busy}
              aria-busy={busy}
              onClick={() => void send('authorize', accountId)}
            >
              {t('continue')}
            </button>
          </>
        ) : active ? (
          <>
            {plan?.problem === 'limit' && (
              <button
                type="button"
                className="fl-btn-secondary"
                disabled={busy}
                aria-busy={busy}
                onClick={() => void send('resume')}
              >
                {common('retry')}
              </button>
            )}
            <button
              type="button"
              className="fl-btn-secondary"
              disabled={busy}
              aria-busy={busy}
              onClick={() => {
                setSelected(active.id)
                void send('disconnect')
              }}
            >
              {t('disconnect')}
            </button>
          </>
        ) : null}
        {usage}
      </div>
      <Modal open={welcome} onClose={() => setWelcome(false)} size="confirm">
        <div className="fl-modal-body space-y-4 p-6">
          <ModalTitle className="text-fl-fg font-semibold">
            {t('using')}
          </ModalTitle>
          <ModalDescription className="text-fl-muted-1 text-sm">
            {t('description')}
          </ModalDescription>
          <ModalClose className="fl-btn-primary">{common('done')}</ModalClose>
        </div>
      </Modal>
    </section>
  )
}
