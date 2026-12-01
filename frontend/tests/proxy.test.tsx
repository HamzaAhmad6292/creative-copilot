import { describe, expect, it, vi } from 'vitest';
import proxy from '../api/proxy';

describe('internal app proxy', () => {
  it('reads the binding at invocation and preserves API path, prefix and query', async () => {
    vi.stubEnv('APP_URL', 'https://internal.example/service-prefix/');
    const upstream = vi.fn().mockResolvedValue(new Response('{"status":"ok"}', { headers: { 'content-type': 'application/json' } }));
    vi.stubGlobal('fetch', upstream);
    const response = await proxy.fetch(new Request('https://preview.example/api/health?check=yes'));
    expect(upstream.mock.calls[0][0].href).toBe('https://internal.example/service-prefix/api/health?check=yes');
    expect(await response.json()).toEqual({ status: 'ok' });
    expect(response.headers.get('cache-control')).toBe('no-store');
  });

  it('forwards raw multipart bytes and its boundary without JSON parsing', async () => {
    vi.stubEnv('APP_URL', 'https://internal.example/');
    const upstream = vi.fn().mockResolvedValue(new Response('{"status":"queued"}', { status: 202 }));
    vi.stubGlobal('fetch', upstream);
    const raw = '--fixture\r\nContent-Disposition: form-data; name="file"; filename="guide.txt"\r\n\r\nBrand rules\r\n--fixture--\r\n';
    const response = await proxy.fetch(new Request('https://preview.example/api/conversations/c1/uploads', { method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=fixture', 'connection': 'keep-alive, x-internal', 'x-internal': 'remove-me' }, body: raw }));
    const init = upstream.mock.calls[0][1];
    expect(init.method).toBe('POST');
    expect(new TextDecoder().decode(init.body)).toBe(raw);
    expect(init.headers.get('content-type')).toBe('multipart/form-data; boundary=fixture');
    expect(init.headers.has('x-internal')).toBe(false);
    expect(response.status).toBe(202);
  });

  it('does not allow the caller to choose an arbitrary upstream host', async () => {
    vi.stubEnv('APP_URL', 'https://internal.example/');
    const upstream = vi.fn().mockResolvedValue(new Response('ok'));
    vi.stubGlobal('fetch', upstream);
    await proxy.fetch(new Request('https://preview.example/api/https://attacker.example/path'));
    expect(upstream.mock.calls[0][0].origin).toBe('https://internal.example');
  });

  it('returns actionable 503 when runtime binding is absent', async () => {
    vi.stubEnv('APP_URL', '');
    const response = await proxy.fetch(new Request('https://preview.example/api/health'));
    expect(response.status).toBe(503);
    expect((await response.json()).detail).toContain('binding');
  });

  it('rejects non-API paths before making a service request', async () => {
    const upstream = vi.fn(); vi.stubGlobal('fetch', upstream);
    expect((await proxy.fetch(new Request('https://preview.example/'))).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });

  it('rewrites canonical API redirects without exposing private hosts or hop headers', async () => {
    vi.stubEnv('APP_URL', 'https://internal.example/service-prefix/?binding=private');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 307, headers: { location: 'https://internal.example/service-prefix/api/health?binding=private', connection: 'close' } })));
    const response = await proxy.fetch(new Request('https://preview.example/api/health/'));
    expect(response.status).toBe(307);
    expect(response.headers.get('location')).toBe('/api/health');
    expect(response.headers.has('connection')).toBe(false);
  });

  it('rejects unexpected redirects to other services', async () => {
    vi.stubEnv('APP_URL', 'https://internal.example/');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 302, headers: { location: 'https://attacker.example/' } })));
    expect((await proxy.fetch(new Request('https://preview.example/api/health'))).status).toBe(502);
  });

  it('does not leak private URLs or exception text on failure', async () => {
    vi.stubEnv('APP_URL', 'https://secret.internal.example/');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('Failed https://secret.internal.example/credential')));
    const response = await proxy.fetch(new Request('https://preview.example/api/health'));
    expect(response.status).toBe(502);
    expect(await response.text()).not.toContain('secret.internal');
  });
});
