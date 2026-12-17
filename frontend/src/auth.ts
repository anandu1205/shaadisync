const domain = import.meta.env.VITE_COGNITO_DOMAIN?.replace(/\/$/, '')
const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID
const callback = window.location.origin + '/'
const storageKey = 'shaadisync-oauth'
export const cloudAuth = Boolean(domain && clientId)

function random() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte =>
    byte.toString(16).padStart(2, '0')).join('')
}

export async function signIn() {
  const verifier = random()
  const state = random()
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  const challenge = btoa(String.fromCharCode(...new Uint8Array(digest)))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  sessionStorage.setItem(storageKey, JSON.stringify({verifier, state}))
  const query = new URLSearchParams({
    response_type: 'code', client_id: clientId, redirect_uri: callback, scope: 'openid',
    state, code_challenge_method: 'S256', code_challenge: challenge,
  })
  location.assign(domain + '/oauth2/authorize?' + query)
}

export async function finishSignIn(): Promise<string | undefined> {
  if (!cloudAuth) return
  const query = new URLSearchParams(location.search)
  if (!query.has('code') && !query.has('error')) return
  history.replaceState(null, '', callback)
  const pending = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
  sessionStorage.removeItem(storageKey)
  const code = query.get('code')
  if (!pending || !code || query.get('state') !== pending.state) {
    throw new Error('Sign-in could not be verified. Start sign-in again.')
  }
  const response = await fetch(domain + '/oauth2/token', {
    method: 'POST',
    body: new URLSearchParams({
      grant_type: 'authorization_code', client_id: clientId, code,
      code_verifier: pending.verifier, redirect_uri: callback,
    }),
    signal: AbortSignal.timeout(15000),
  })
  if (!response.ok) throw new Error('Sign-in expired. Start sign-in again.')
  const data = await response.json()
  if (typeof data.access_token !== 'string') throw new Error('Sign-in did not return an access token.')
  return data.access_token
}

export function signOut() {
  const query = new URLSearchParams({client_id: clientId, logout_uri: callback})
  location.assign(domain + '/logout?' + query)
}
