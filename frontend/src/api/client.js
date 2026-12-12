const ACCESS_KEY = 'urban_mfc_access_token';
const REFRESH_KEY = 'urban_mfc_refresh_token';
let refreshPromise = null;

export function saveTokens(tokens) {
  sessionStorage.setItem(ACCESS_KEY, tokens.access_token);
  sessionStorage.setItem(REFRESH_KEY, tokens.refresh_token);
}

export function clearTokens() {
  sessionStorage.removeItem(ACCESS_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
}

export async function readApiResponse(response) {
  const contentType = response.headers.get('content-type')?.toLowerCase() || '';
  if (contentType.includes('application/json') || contentType.includes('+json')) {
    try {
      return await response.json();
    } catch {
      if (!response.ok) {
        throw new Error(`${response.status} ${response.statusText || 'Request failed'}`);
      }
      throw new Error(`${response.status} ${response.statusText || 'Invalid JSON response'}`);
    }
  }

  const statusMessage = `${response.status} ${response.statusText || 'Request failed'}`;
  const body = (await response.text()).trim();
  if (!response.ok) {
    const safeDetail = body && !body.startsWith('<') ? `: ${body.slice(0, 240)}` : '';
    throw new Error(`${statusMessage}${safeDetail}`);
  }
  throw new Error(`${statusMessage}: expected a JSON response`);
}

async function refreshTokens() {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const refreshToken = sessionStorage.getItem(REFRESH_KEY);
      if (!refreshToken) throw new Error('No refresh token');
      const response = await fetch('/api/auth/refresh', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!response.ok) throw new Error('Session expired');
      const tokens = await readApiResponse(response);
      saveTokens(tokens);
      return tokens.access_token;
    })().finally(() => { refreshPromise = null; });
  }
  return refreshPromise;
}

export async function apiFetch(url, options = {}) {
  const makeRequest = (accessToken) => {
    const headers = new Headers(options.headers || {});
    if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`);
    return fetch(url, { ...options, headers });
  };
  let token = sessionStorage.getItem(ACCESS_KEY);
  let response = await makeRequest(token);
  const isAuthRoute = url.includes('/api/auth/login') || url.includes('/api/auth/refresh');
  if (response.status === 401 && !isAuthRoute && sessionStorage.getItem(REFRESH_KEY)) {
    try {
      token = await refreshTokens();
      response = await makeRequest(token);
    } catch {
      clearTokens();
      window.dispatchEvent(new Event('urban-mfc-session-expired'));
    }
  }
  return response;
}
