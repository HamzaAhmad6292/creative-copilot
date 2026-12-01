/** Runtime-only caller of the internal FastAPI service. Never import in the UI. */
const hopHeaders = ['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade', 'host', 'content-length'];

export default {
  async fetch(request: Request): Promise<Response> {
    const incoming = new URL(request.url);
    if (!incoming.pathname.startsWith('/api/')) {
      return Response.json({ detail: 'API route not found' }, { status: 404 });
    }
    // This lookup must happen during invocation, never in Vite config/builds.
    const binding = process.env.APP_URL;
    if (!binding) {
      return Response.json({ detail: 'Internal app service binding is unavailable' }, { status: 503 });
    }
    try {
      const base = new URL(binding);
      if (!['http:', 'https:'].includes(base.protocol)) throw new Error('Invalid binding');
      base.pathname = base.pathname.replace(/\/?$/, '/');
      const target = new URL(incoming.pathname.slice(1), base);
      for (const [key, value] of base.searchParams) target.searchParams.append(key, value);
      for (const [key, value] of incoming.searchParams) target.searchParams.append(key, value);
      const headers = new Headers(request.headers);
      const connectionTokens = (headers.get('connection') || '').split(',').map(value => value.trim()).filter(Boolean);
      for (const name of [...hopHeaders, ...connectionTokens]) headers.delete(name);
      // Fetch may decompress upstream bodies; do not carry stale compression headers.
      headers.set('accept-encoding', 'identity');
      const body = ['GET', 'HEAD'].includes(request.method) ? undefined : await request.arrayBuffer();
      const upstream = await fetch(target, {
        method: request.method, headers, body, redirect: 'manual',
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(240_000)]),
      });
      const outgoing = new Headers(upstream.headers);
      for (const name of [...hopHeaders, 'content-encoding']) outgoing.delete(name);
      // Rewrite API canonicalization redirects back to the public API path.
      // Never send the internal host, path prefix or binding query to the browser.
      const location = outgoing.get('location');
      if (location) {
        const redirect = new URL(location, target);
        const publicPath = redirect.pathname.startsWith(base.pathname)
          ? '/' + redirect.pathname.slice(base.pathname.length) : redirect.pathname;
        if (redirect.origin !== base.origin || !publicPath.startsWith('/api/')) {
          return Response.json({ detail: 'Unexpected internal app redirect' }, { status: 502 });
        }
        for (const key of base.searchParams.keys()) redirect.searchParams.delete(key);
        outgoing.set('location', publicPath + redirect.search);
      }
      outgoing.set('cache-control', 'no-store');
      return new Response(upstream.body, { status: upstream.status, headers: outgoing });
    } catch {
      // Do not send exception strings: they may include the private binding URL.
      return Response.json({ detail: 'Internal app service request failed. Retry the request.' }, { status: 502 });
    }
  },
};
