# APIS dashboard

Next.js 16.5 with Node 24. Run `npm ci`, copy `.env.example` to `.env.local`, configure Google OAuth, operator email allowlist, strong session secret and backend service access, then run `npm run dev`. See the repository [quickstart](../QUICKSTART.md).

The browser calls `/api/backend`; the server forwards authenticated requests. Never expose the backend key through a `NEXT_PUBLIC_` variable. Missing auth configuration fails closed. API types live in `src/lib/api-types.ts`; integration tests exercise the actual proxy and backend contracts. Validate with `npm test`, `npm run lint`, `npm run typecheck` and `npm run build`.

The pinned Geist package supplies the dashboard fonts locally, so the production build does not need to contact Google Fonts.

The scoped `tooling/native-glob` adapter replaces the vulnerable fast-glob dependency used only for Next's ESLint root directory discovery, preserving the framework lint rules. Node 24 provides the native glob API. Its supported contract is tested; do not use it as a general fast-glob replacement.
