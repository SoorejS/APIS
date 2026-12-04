import { getToken } from "next-auth/jwt";
import { NextRequest, NextResponse } from "next/server";

export default async function proxy(request: NextRequest) {
  const secret = process.env.NEXTAUTH_SECRET;
  const token = secret && secret.length >= 32 ? await getToken({ req: request, secret }) : null;
  const allowed = (process.env.APIS_OPERATOR_EMAILS || "").split(",").map(v => v.trim().toLowerCase()).filter(Boolean);
  if (!token?.email || !allowed.includes(token.email.toLowerCase())) {
    return NextResponse.redirect(new URL("/login", request.url));
  }
  return NextResponse.next();
}

export const config = { matcher: ["/((?!login|api|_next/static|_next/image|favicon.ico).*)"] };
