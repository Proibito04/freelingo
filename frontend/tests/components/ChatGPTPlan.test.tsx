import { StrictMode } from 'react'
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatGPTPlan } from '@/components/settings/ChatGPTPlan'
import { GET } from '@/app/api/chatgpt/callback/route'
import { useAuthStore } from '@/store/auth'
import { SUPPORTED_LOCALES } from '@/lib/locales'
import en from '../../../messages/en.json'

const { api, catalog } = vi.hoisted(() => ({
  api: vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(),
  catalog: [{ slug: 'gpt-other', name: 'GPT Other' }],
}))
// The model list is a side request; keep it out of the main call sequence.
vi.mock('@/lib/api', () => ({
  apiFetch: (url: string, init?: RequestInit) =>
    url === '/api/chatgpt/models'
      ? Promise.resolve(Response.json({ models: catalog }))
      : api(url, init),
}))
vi.mock('next-intl', () => ({
  useTranslations: (ns: string) => (key: string) => `${ns}.${key}`,
}))

const profile = { id: 'a1b2c3', email: 'learner@example.com' }
const linked = { accounts: [profile], active: profile.id, model: 'gpt-test' }
const ticket = 'x'.repeat(43)

beforeEach(() => {
  vi.resetAllMocks()
  useAuthStore.getState().startSession('test-session')
  window.history.replaceState(null, '', '/settings/account')
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('ChatGPT plan', () => {
  it('redeems the loopback ticket exactly once and clears the fragment', async () => {
    window.history.replaceState(null, '', `#chatgpt=${ticket}`)
    api.mockResolvedValueOnce(Response.json({ ...linked, welcome: true }))
    render(
      <StrictMode>
        <ChatGPTPlan />
      </StrictMode>
    )
    expect(
      await screen.findByText('gpt-test', { exact: false })
    ).toBeInTheDocument()
    expect(api).toHaveBeenCalledTimes(1)
    expect(api).toHaveBeenCalledWith(
      '/api/chatgpt/complete',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ ticket }),
      })
    )
    expect(window.location.hash).toBe('#chatgpt')
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'common.done' }))
    expect(
      await screen.findByRole('link', { name: 'chatgpt.manage' })
    ).toHaveAttribute('href', 'https://chatgpt.com/settings/usage')
  })

  it('keeps denied authorization separate from a connected plan', async () => {
    window.history.replaceState(null, '', '#chatgpt=denied')
    api.mockResolvedValueOnce(Response.json({ accounts: [], active: null }))
    render(<ChatGPTPlan />)
    expect(await screen.findByText('chatgpt.continue')).toBeEnabled()
    expect(screen.getByRole('alert')).toHaveTextContent('chatgpt.denied')
    expect(api.mock.calls[0][0]).toBe('/api/chatgpt')
    expect(api).toHaveBeenCalledTimes(1)
  })

  it('uses the selected saved account and current browser origin', async () => {
    api.mockResolvedValueOnce(Response.json({ ...linked, active: null }))
    api.mockResolvedValueOnce(
      Response.json({ url: 'https://untrusted.invalid' })
    )
    render(<ChatGPTPlan />)
    fireEvent.click(await screen.findByText('chatgpt.continue'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'common.errorMessage'
    )
    expect(api).toHaveBeenLastCalledWith(
      '/api/chatgpt/authorize',
      expect.objectContaining({
        body: JSON.stringify({
          origin: window.location.origin,
          account_id: profile.id,
        }),
      })
    )
  })

  it('shows usage controls when the plan is paused and only resumes on request', async () => {
    api.mockResolvedValueOnce(Response.json({ ...linked, problem: 'limit' }))
    api.mockResolvedValueOnce(Response.json(linked))
    render(<ChatGPTPlan />)
    expect(await screen.findByRole('alert')).toHaveTextContent('chatgpt.limit')
    expect(api).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByText('common.retry'))
    expect(await screen.findByText('chatgpt.using')).toBeInTheDocument()
    expect(api.mock.calls[1][0]).toBe('/api/chatgpt/resume')
  })

  it('lets the user disconnect while a focus refresh is pending', async () => {
    const pending = Promise.withResolvers<Response>()
    api.mockResolvedValueOnce(Response.json(linked))
    api.mockReturnValueOnce(pending.promise)
    api.mockResolvedValueOnce(Response.json({ ...linked, active: null }))
    render(<ChatGPTPlan />)
    const button = await screen.findByText('chatgpt.disconnect')
    fireEvent.focus(window)
    await waitFor(() => expect(api).toHaveBeenCalledTimes(2))
    fireEvent.click(button)
    expect(await screen.findByText('chatgpt.continue')).toBeEnabled()
    expect(api.mock.calls[1][1]?.signal?.aborted).toBe(true)
    pending.resolve(Response.json(linked))
    await pending.promise
    expect(screen.queryByText('chatgpt.disconnect')).toBeNull()
  })

  it('saves the chosen model and effort', async () => {
    api.mockResolvedValueOnce(Response.json(linked))
    api.mockResolvedValueOnce(
      Response.json({ ...linked, chosen_model: 'gpt-other' })
    )
    render(<ChatGPTPlan />)
    fireEvent.change(await screen.findByLabelText('chatgpt.model'), {
      target: { value: 'gpt-other' },
    })
    await waitFor(() =>
      expect(screen.getByLabelText('chatgpt.model')).toHaveValue('gpt-other')
    )
    expect(api).toHaveBeenLastCalledWith(
      '/api/chatgpt/preferences',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({ model: 'gpt-other', effort: null }),
      })
    )
  })

  it('warns when remote revocation could not be confirmed', async () => {
    api.mockResolvedValueOnce(Response.json(linked))
    api.mockResolvedValueOnce(
      Response.json({ ...linked, active: null, revoked: false })
    )
    render(<ChatGPTPlan />)
    fireEvent.click(await screen.findByText('chatgpt.disconnect'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'chatgpt.revocation'
    )
    expect(api.mock.calls[1][1]?.method).toBe('DELETE')
    expect(screen.getByText('chatgpt.continue')).toBeInTheDocument()
  })

  it('does not publish the old account after logout', async () => {
    const pending = Promise.withResolvers<Response>()
    api.mockReturnValueOnce(pending.promise)
    render(<ChatGPTPlan />)
    await waitFor(() => expect(api).toHaveBeenCalled())
    useAuthStore.getState().logout()
    pending.resolve(Response.json(linked))
    await pending.promise
    expect(screen.queryByText('chatgpt.using')).toBeNull()
  })

  it('offers the account settings link before AI use', async () => {
    api.mockResolvedValueOnce(Response.json({ accounts: [], active: null }))
    render(<ChatGPTPlan compact />)
    expect(
      await screen.findByRole('link', { name: 'chatgpt.connect' })
    ).toHaveAttribute('href', '/settings/account#chatgpt')
  })

  it.each(SUPPORTED_LOCALES)('provides plan messages in %s', async (locale) => {
    const { default: messages } = await import(
      `../../../messages/${locale}.json`
    )
    expect(Object.keys(messages.chatgpt).sort()).toEqual(
      Object.keys(en.chatgpt).sort()
    )
  })
})

describe('loopback callback', () => {
  it('forwards only OAuth fields to FreeLingo and redirects without the code', async () => {
    const location = `http://localhost:3000/settings/account#chatgpt=${ticket}`
    const post = vi.fn().mockResolvedValue(Response.json({ location }))
    vi.stubGlobal('fetch', post)
    const result = await GET(
      new Request(
        'http://127.0.0.1:3000/api/chatgpt/callback?code=private&state=s&client_id=client&next=https://other.invalid'
      )
    )
    expect(post).toHaveBeenCalledTimes(1)
    const [url, options] = post.mock.calls[0]
    expect(url).toMatch(/\/api\/chatgpt\/callback$/)
    expect(options.method).toBe('POST')
    expect(JSON.parse(options.body)).toEqual({
      state: 's',
      code: 'private',
      client_id: 'client',
      error: null,
    })
    expect(result.status).toBe(303)
    expect(result.headers.get('Location')).toBe(location)
    expect(result.headers.get('Referrer-Policy')).toBe('no-referrer')
    expect(result.headers.get('Cache-Control')).toBe('no-store')
  })

  it('never reflects provider errors or codes', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('private', { status: 400 }))
    )
    const result = await GET(
      new Request('http://127.0.0.1:3000/api/chatgpt/callback?code=private')
    )
    expect(result.status).toBe(400)
    expect(await result.text()).not.toContain('private')
  })
})
