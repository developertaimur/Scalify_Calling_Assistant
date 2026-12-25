import { cookies } from "next/headers";
import { NextResponse } from "next/server";

const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";

export async function POST() {
  const cookieStore = await cookies();
  const token = cookieStore.get("scalify_session")?.value;
  if (token) {
    await fetch(`${BACKEND}/api/v1/auth/logout`, {
      method: "POST",
      headers: { "X-Session-Token": token },
    }).catch(() => undefined);
  }
  const res = NextResponse.json({ ok: true });
  res.cookies.set("scalify_session", "", { httpOnly: true, path: "/", maxAge: 0 });
  return res;
}
