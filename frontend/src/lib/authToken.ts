const KEY = "pa_token";

export function getToken(): string | null {
  try {
    const s = sessionStorage.getItem(KEY);
    if (s) return s;
  } catch {
    /* ignore */
  }
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Returns false if neither storage could persist (private mode, blocked cookies, quota). */
export function setToken(token: string): boolean {
  try {
    sessionStorage.setItem(KEY, token);
    if (sessionStorage.getItem(KEY) === token) return true;
  } catch {
    /* try localStorage */
  }
  try {
    localStorage.setItem(KEY, token);
    return localStorage.getItem(KEY) === token;
  } catch {
    return false;
  }
}

export function clearToken() {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}

export function authHeaders(): Record<string, string> {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
}
