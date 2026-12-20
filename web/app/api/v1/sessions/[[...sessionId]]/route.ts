import type { NextRequest } from "next/server";
import { clientIpHeader } from "../../../../../lib/client-ip";

type RouteContext = { params: Promise<{ sessionId?: string[] }> };

async function readBoundedBody(request: NextRequest, maxBytes: number): Promise<string> {
  const declaredLength = Number(request.headers.get("content-length") || "0");
  if (Number.isFinite(declaredLength) && declaredLength > maxBytes) {
    throw new Error("BODY_TOO_LARGE");
  }
  if (!request.body) return "";
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > maxBytes) {
      await reader.cancel();
      throw new Error("BODY_TOO_LARGE");
    }
    chunks.push(value);
  }
  const combined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { combined.set(chunk, offset); offset += chunk.byteLength; }
  return new TextDecoder().decode(combined);
}

async function forward(request: NextRequest, context: RouteContext) {
  const authorization = request.headers.get("authorization") || "";
  if (!/^Bearer\s+\S{20,16384}$/.test(authorization)) {
    return Response.json({ detail: "A valid signed-in session is required." }, { status: 401 });
  }

  const { sessionId = [] } = await context.params;
  if (sessionId.length > 1 || (sessionId[0] && !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(sessionId[0]))) {
    return Response.json({ detail: "Invalid session identifier." }, { status: 400 });
  }

  const base = (process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "https://ai-council-api-rqsy.onrender.com").replace(/\/+$/, "");
  const suffix = sessionId.length ? `/${encodeURIComponent(sessionId[0])}` : "";
  const upstreamUrl = `${base}/api/v1/sessions${suffix}${request.nextUrl.search}`;
  const method = request.method.toUpperCase();
  let body: string | undefined;
  if (method !== "GET" && method !== "DELETE") {
    const contentType = (request.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (contentType !== "application/json") {
      return Response.json({ detail: "Session requests must use JSON." }, { status: 415 });
    }
    try { body = await readBoundedBody(request, 300 * 1024); }
    catch { return Response.json({ detail: "Session request is too large." }, { status: 413 }); }
  }

  const headers = new Headers({
    Authorization: authorization,
    Accept: "application/json",
  });
  if (body !== undefined) headers.set("Content-Type", "application/json");
  if (process.env.COUNCIL_GATEWAY_SECRET) {
    headers.set("x-council-gateway-key", process.env.COUNCIL_GATEWAY_SECRET);
  }
  for (const [name, value] of Object.entries(clientIpHeader(request))) headers.set(name, value);

  try {
    const upstream = await fetch(upstreamUrl, {
      method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(15000),
    });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") || "application/json",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return Response.json({ detail: "Session storage is temporarily unavailable." }, { status: 503 });
  }
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
export const DELETE = forward;
