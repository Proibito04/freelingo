// The OpenAI public-client redirect must reach 127.0.0.1. The original app
// session may be on localhost, so forward only the callback fields for staging.
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams
  const headers = {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
  }
  const backend = process.env.BACKEND_URL || 'http://backend:8000'
  try {
    const response = await fetch(`${backend}/api/chatgpt/callback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(10_000),
      body: JSON.stringify({
        state: params.get('state'),
        code: params.get('code'),
        client_id: params.get('client_id'),
        error: params.get('error'),
      }),
    })
    if (response.ok) {
      // The backend selects the return origin from an allowlist at sign-in.
      const { location } = await response.json()
      return new Response(null, {
        status: 303,
        headers: { ...headers, Location: location },
      })
    }
  } catch {
    // Don't log the callback URL or render provider details.
  }
  return new Response('Sign-in expired. Return to FreeLingo and try again.', {
    status: 400,
    headers,
  })
}
