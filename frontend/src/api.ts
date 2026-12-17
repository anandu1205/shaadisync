let token: string | undefined
const base = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) {
    super(message)
  }
}

export function setAccessToken(value?: string) {
  token = value
}

export async function request<T>(
  path: string, {method = 'GET', body, key, match, csv, timeoutMs = 27000}: {
    method?: string; body?: unknown; key?: string; match?: string; csv?: File; timeoutMs?: number
  } = {},
): Promise<{data: T; etag: string | null; status: number}> {
  const headers = new Headers()
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (key) headers.set('Idempotency-Key', key)
  if (match) headers.set('If-Match', match)
  if (csv) headers.set('Content-Type', 'text/csv')
  if (body !== undefined) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(base + '/v1' + path, {
      method, headers, body: csv ?? (body === undefined ? undefined : JSON.stringify(body)),
      signal: AbortSignal.timeout(timeoutMs),
    })
  } catch {
    throw new ApiError(0, 'The connection timed out or the server is unavailable.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(response.status, response.status === 401 ? 'Your session has expired. Sign in again.' :
      data?.error?.message || data?.message || 'The request failed (' + response.status + ').',
    data?.error?.code || data?.code)
  }
  return {data: data as T, etag: response.headers.get('ETag'), status: response.status}
}
