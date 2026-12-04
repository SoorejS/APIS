import { getServerSession } from "next-auth";
import { authOptions, operatorAllowed } from "@/lib/auth";
import { createHash } from "node:crypto";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

async function forward(request: Request, context: { params: Promise<{ path: string[] }> }) {
  if (!process.env.NEXTAUTH_SECRET || process.env.NEXTAUTH_SECRET.length < 32 || !process.env.APIS_API_KEY) {
    return Response.json({ detail: "Service access is not configured" }, { status: 503 });
  }
  const session = await getServerSession(authOptions);
  if (!session?.user?.email || !operatorAllowed(session.user.email)) {
    return Response.json({ detail: "Sign-in required" }, { status: 401 });
  }
  const incoming = new URL(request.url);
  // Next may expose its internal listen address in request.url behind a proxy.
  // Validate against the operator-configured public origin, never forwarded headers.
  let publicOrigin: string;
  try { publicOrigin = new URL(process.env.NEXTAUTH_URL || incoming.origin).origin; }
  catch { return Response.json({ detail: "Service origin is not configured" }, { status: 503 }); }
  if (!["GET", "HEAD"].includes(request.method) && request.headers.get("origin") !== publicOrigin) {
    return Response.json({ detail: "Invalid request origin" }, { status: 403 });
  }
  const { path } = await context.params;
  if (!path.length || !["v1", "v2"].includes(path[0]) || path.some(p => !/^[a-zA-Z0-9_-]+$/.test(p))) {
    return Response.json({ detail: "Unknown API path" }, { status: 404 });
  }
  const base = new URL(process.env.APIS_BACKEND_URL || "http://127.0.0.1:8000");
  const target = new URL(`/api/${path.join("/")}${incoming.search}`, base);
  const actor = createHash("sha256").update(session.user.email.toLowerCase()).digest("hex");
  try {
    const response = await fetch(target, {
      method: request.method,
      headers: { Authorization: `Bearer ${process.env.APIS_API_KEY}`, "Content-Type": "application/json", "X-Actor-ID": actor,
        ...(request.headers.get("idempotency-key") ? { "Idempotency-Key": request.headers.get("idempotency-key")! } : {}) },
      body: ["GET", "HEAD"].includes(request.method) ? undefined : await request.text(),
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(120000),
    });
    return new Response(response.body, { status: response.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store",
      ...(response.headers.get("x-request-id") ? { "X-Request-ID": response.headers.get("x-request-id")! } : {}) } });
  } catch {
    return Response.json({ detail: "The application service is unavailable" }, { status: 503 });
  }
}

export { forward as GET, forward as POST, forward as PATCH, forward as DELETE };
