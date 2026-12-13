import { auth } from "../../../../../lib/auth/server";

export const dynamic = "force-dynamic";

export async function GET() {
  const { data: session, error } = await auth.getSession();
  const token = session?.session?.token;
  if (error || !token) {
    return Response.json({ detail: "A valid signed-in session is required." }, { status: 401 });
  }
  const base = (process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "https://ai-council-api-rqsy.onrender.com").replace(/\/+$/, "");
  const upstream = await fetch(`${base}/api/v1/account/export`, {
    headers: {
      Authorization: `Bearer ${token}`,
      ...(process.env.COUNCIL_GATEWAY_SECRET ? { "x-council-gateway-key": process.env.COUNCIL_GATEWAY_SECRET } : {}),
      Accept: "application/json",
    },
    cache: "no-store",
    redirect: "manual",
  });
  if (!upstream.ok) {
    return Response.json({ detail: "Unable to export account data right now." }, { status: upstream.status });
  }
  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Content-Disposition": 'attachment; filename="ai-council-account-export.json"',
      "Cache-Control": "private, no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
