import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, wsUrl } from './api';

function mockFetch(status: number, body: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
}

afterEach(() => vi.restoreAllMocks());

describe('api client', () => {
  it('maps the structured EAOS error body to ApiError', async () => {
    mockFetch(404, { error: { code: 'NOT_FOUND', message: "agent 'ghost' is not registered" } });
    const err = await api.agent('ghost').catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: 'NOT_FOUND', message: "agent 'ghost' is not registered" });
  });

  it('turns FastAPI validation errors into one readable message', async () => {
    mockFetch(422, { detail: [{ loc: ['body', 'objective'], msg: 'Field required' },
                               { loc: ['body', 'max_parallel'], msg: 'must be >= 1' }] });
    const err = await api.createRun({}).catch((e) => e);
    expect(err.code).toBe('INVALID_REQUEST');
    expect(err.message).toBe('objective: Field required; max_parallel: must be >= 1');
  });

  it('reports an unreachable API as a network error, not a crash', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));
    const err = await api.overview().catch((e) => e);
    expect(err).toMatchObject({ status: 0, code: 'NETWORK' });
  });

  it('treats an empty 5xx from the proxy as "API not answering"', async () => {
    mockFetch(500, undefined);
    const err = await api.overview().catch((e) => e);
    expect(err).toMatchObject({ status: 500, code: 'NETWORK' });
  });

  it('handles 204 No Content and sends JSON bodies', async () => {
    const spy = mockFetch(204, undefined);
    await expect(api.deleteAgent('x')).resolves.toBeUndefined();
    mockFetch(200, { id: 'r1' });
    await api.createRun({ objective: 'o', artifacts: { 'a.log': 'x' } });
    const [, init] = vi.mocked(globalThis.fetch).mock.calls.at(-1)!;
    expect(JSON.parse(String(init!.body))).toEqual({ objective: 'o', artifacts: { 'a.log': 'x' } });
    expect(spy).toHaveBeenCalled();
  });

  it('sends the stored API key as a bearer token, and signals sign-in on 401', async () => {
    sessionStorage.setItem('eaos-api-key', 'k-123');
    mockFetch(200, []);
    await api.agents();
    const [, init] = vi.mocked(globalThis.fetch).mock.calls.at(-1)!;
    expect((init!.headers as Record<string, string>).Authorization).toBe('Bearer k-123');
    const onUnauthorized = vi.fn();
    window.addEventListener('eaos:unauthorized', onUnauthorized);
    mockFetch(401, { error: { code: 'UNAUTHORIZED', message: 'missing or invalid API key' } });
    await api.agents().catch(() => undefined);
    expect(onUnauthorized).toHaveBeenCalledOnce();
    window.removeEventListener('eaos:unauthorized', onUnauthorized);
    sessionStorage.clear();
  });

  it('builds same-origin WebSocket URLs', () => {
    expect(wsUrl('/runs/r1/stream')).toBe(`ws://${window.location.host}/api/v1/runs/r1/stream`);
  });
});
