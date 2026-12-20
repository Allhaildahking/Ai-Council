import { auth } from "../../../../../lib/auth/server";
import { clientIpHeader } from "../../../../../lib/client-ip";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const { data: session, error } = await auth.getSession();
  const token = session?.session?.token;
  if (error || !token) {
    return Response.json({ detail: "A valid signed-in session is required." }, { status: 401 });
  }
  const base = (process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "https://ai-council-api-rqsy.onrender.com").replace(/\/+$/, "");
  let upstream: Response;
  try {
    upstream = await fetch(`${base}/api/v1/account/export`, {
      headers: {
        Authorization: `Bearer ${token}`,
        ...(process.env.COUNCIL_GATEWAY_SECRET ? { "x-council-gateway-key": process.env.COUNCIL_GATEWAY_SECRET } : {}),
        ...clientIpHeader(request),
        Accept: "application/json",
      },
      cache: "no-store",
      redirect: "manual",
    });
  } catch {
    return Response.json({ detail: "The export service could not be reached. No partial file was created." }, { status: 502 });
  }
  if (!upstream.ok) {
    const detail = upstream.status === 413
      ? "This account is larger than the current export limit. No partial file was created."
      : "Unable to export account data right now.";
    return Response.json({ detail }, { status: upstream.status });
  }

  let payload: { complete?: boolean; data?: Record<string, unknown>; row_counts?: Record<string, number> };
  try {
    payload = await upstream.json();
  } catch {
    return Response.json({ detail: "The export service returned invalid JSON. No partial file was created." }, { status: 502 });
  }
  const data = payload?.data;
  const counts = payload?.row_counts;
  const valid = payload?.complete === true
    && !!data && typeof data === "object" && !Array.isArray(data)
    && !!counts && typeof counts === "object" && !Array.isArray(counts)
    && Object.entries(data).every(([table, rows]) => Array.isArray(rows) && counts[table] === rows.length);
  if (!valid) {
    return Response.json({ detail: "The export did not pass its completeness check. No partial file was created." }, { status: 502 });
  }

  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Content-Disposition": 'attachment; filename="ai-council-account-export.json"',
      "Cache-Control": "private, no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Export-Complete": "true",
    },
  });
}
