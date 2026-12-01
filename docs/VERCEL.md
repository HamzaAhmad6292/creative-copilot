# Vercel multi-service temporary preview

The user approved proceeding with this temporary-preview topology and deployment. The backend remains internal; the public frontend calls it through a runtime binding.

## Proposed topology

- `frontend`: Vite UI plus a Node server function in `frontend/api/proxy.ts`. Public at `/`; `/api/*` selects that proxy function through the first top-level rewrite.
- `app`: FastAPI at repository root, exported as `app` by `app.py`. Internal only: there is no public rewrite targeting it. It continues to receive `/api/*`, so existing Python routes remain unchanged. Its `/docs` and `/openapi.json` remain internal.
- Caller-side binding: `frontend` calls `app` through `APP_URL`, injected by Vercel at runtime. Do not set this variable manually or expose it as `VITE_APP_URL`. The browser continues fetching the same-origin `/api/*` paths.
- No binding in the reverse direction: the backend does not call the frontend. Gemini is an external API, not a Vercel service binding.

`destination.path` selects the proxy route within the frontend service while preserving the original request path seen by the handler. The proxy forwards that original API path, query, method and raw request body to the bound service. It does not follow upstream redirects, expose the internal URL in errors, or cache API responses. Multipart boundaries and bytes remain intact. Canonical API redirects are rewritten to public API paths.

## Temporary storage accepted by the user

When Vercel injects `VERCEL=1`, settings select `tempfile.gettempdir()/creative-copilot-preview` (normally `/tmp/creative-copilot-preview` in the deployed Python function), rather than the repository's read-only filesystem. The local `.env` data-directory setting cannot accidentally redirect this preview into the checkout. SQLite, checkpoints, uploaded files and traces are **temporary and instance-local**. A cold start, deployment, instance replacement or request routed to another instance may lose a conversation or return 404. Start a new conversation if a session resets. No sticky routing or persistence guarantee is claimed.

The UI displays a preview notice and temporary-session/storage labels. Local `python scripts/start.py` keeps the original durable local data directory and 10 MB upload limit.

In preview mode, uploads use FastAPI/Starlette response background tasks instead of a perpetual lifespan poller. These are best-effort operations within the request invocation, subject to its lifetime and duration limit. This is not a durable job queue. The client receives an accepted upload and polls status, but interruption or instance changes can lose work.

Preview uploads are capped at **3 MB**, below Vercel's default 4.5 MB request-body limit with room for multipart metadata. Both the health endpoint and UI expose this smaller limit. The app and proxy function duration limits are 300 seconds; the proxy's upstream timeout is 240 seconds. Large source/trace responses can also encounter platform response-size limits.

This hosted preview intentionally does not satisfy the original assignment's restart-persistence requirement. The local version still does. A durable hosted version needs shared persistent storage and a durable queue/workflow, not temporary SQLite files.

## Environment and development

Set `GEMINI_API_KEY` in the Vercel project environment variables; optionally set `GEMINI_MODEL`, `COPILOT_REFERENCE_DATE` and token-cost rates. Configure each intended deployment environment. Keep credentials server-side. Project variables are shared by services, so this topology does not constitute a secret-isolation boundary between the Node proxy and Python backend.

Do **not** set `APP_URL`; Vercel manages it from `frontend.bindings`.

Run services together from the repository root:

```powershell
npx vercel@latest dev --local --yes --listen 127.0.0.1:3001
```

Use `vercel dev` without `--local` for a linked Vercel project and its configured environment. `--local` avoids creating/linking a cloud project. In either services mode, Vercel injects the binding. The standalone Vite localhost proxy is disabled when `VERCEL=1`, so it cannot bypass the runtime binding.

The upload and API paths stay `/api/*` throughout browser, proxy and Python routing. Production builds never need a binding value. `.vercelignore` excludes local keys, databases, uploaded files, dependencies and test output from deployment source.

## Verification and limits

After these changes: **50 Python tests passed**, **19 frontend/proxy tests passed**, the **10-case offline evaluation passed**, and the **production TypeScript/Vite build passed**. npm reported zero vulnerabilities when the Node type definitions were added. The original live model evaluation remains documented separately; no model prompts or query logic changed in this configuration work.

- Backend tests cover temporary-path selection, unchanged local storage defaults, request-lifecycle upload processing, advertised upload limits and service topology.
- Node proxy tests cover runtime binding lookup, original path/prefix/query forwarding, multipart bytes, fixed upstream destination, redirects, error sanitization and missing bindings.
- Frontend tests cover existing user workflows; production TypeScript compilation includes the server function.
- Vercel CLI 68.1.0 detected both services when running the command above. Local builder installation failed with Windows `EPERM` on package symlinks before the server could start. No OS security setting was changed to bypass this. Consequently, full `vercel dev` routing/binding injection and hosted deployment remain unverified.
- The downloaded official `vercel.json` schema was used for instance validation. Its declared meta-schema self-validation fails on the provider's schema, so the validator was instantiated directly; this is not a substitute for a successful Vercel build.

Deployment should remain access-protected for evaluation: the app has no user authentication, and public API access can use the configured model quota and view the preview instance's data. A private internal backend does not add end-user authentication to the public proxy.

## Sources

- [Vercel Services](https://vercel.com/docs/services)
- [Service routing and preserved request paths](https://vercel.com/docs/services/routing)
- [Runtime service bindings](https://vercel.com/docs/services/bindings)
- [Node function Web Request handlers](https://vercel.com/docs/functions/runtimes/node-js)
- [Function filesystem](https://vercel.com/docs/functions/runtimes)
- [Function request/body/duration limits](https://vercel.com/docs/functions/limitations)
