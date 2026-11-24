// API key held for this browser tab only (sessionStorage): closing the tab signs out.
const KEY = 'eaos-api-key';
export const UNAUTHORIZED_EVENT = 'eaos:unauthorized';

export function getApiKey(): string | null {
  try {
    return window.sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function setApiKey(key: string | null): void {
  try {
    if (key) window.sessionStorage.setItem(KEY, key);
    else window.sessionStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: the key lives only in memory for this page */
  }
}

/** Called when the server rejects the key (HTTP 401 or WebSocket close 4401). */
export function signalUnauthorized(): void {
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}
