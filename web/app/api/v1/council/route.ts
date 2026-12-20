import { NextRequest } from "next/server";
import { clientIpHeader } from "../../../../lib/client-ip";

export const dynamic = "force-dynamic";

const MAX_COUNCIL_BODY_BYTES = 256 * 1024;

async function readLimitedBody(request: NextRequest, limit: number): Promise<Uint8Array | null> {
  if (!request.body) return new Uint8Array();
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > limit) {
        await reader.cancel();
        return null;
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body;
}

export async function POST(request: NextRequest) {
  const contentType = request.headers.get("content-type") || "";
  const mediaType = contentType.split(";")[0].trim().toLowerCase();
  if (mediaType !== "application/json" && !/^application\/[a-z0-9.+-]+\+json$/.test(mediaType)) {
    return Response.json({ detail: "Council requests must use application/json." }, { status: 415 });
  }

  const contentLength = Number(request.headers.get("content-length") || 0);
  if (Number.isFinite(contentLength) && contentLength > MAX_COUNCIL_BODY_BYTES) {
    return Response.json({ detail: "Council request body is too large." }, { status: 413 });
  }

  const body = await readLimitedBody(request, MAX_COUNCIL_BODY_BYTES);
  if (body === null) {
    return Response.json({ detail: "Council request body is too large." }, { status: 413 });
  }

  const bodyText = new TextDecoder().decode(body);
  try {
    const parsed = JSON.parse(bodyText);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return Response.json({ detail: "Council request must be a JSON object." }, { status: 400 });
    }
  } catch {
    return Response.json({ detail: "Council request contains invalid JSON." }, { status: 400 });
  }

  const authorization = request.headers.get("authorization") || "";
  if (!/^Bearer\s+\S{20,16384}$/.test(authorization)) {
    return Response.json({ detail: "A valid signed-in session is required." }, { status: 401 });
  }

  const base = (process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "https://ai-council-api-rqsy.onrender.com").replace(/\/+$/, "");
  try {
    const upstream = await fetch(`${base}/api/v1/council`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "authorization": authorization,
        "accept": request.headers.get("accept") || "text/event-stream",
        ...(process.env.COUNCIL_GATEWAY_SECRET ? { "x-council-gateway-key": process.env.COUNCIL_GATEWAY_SECRET } : {}),
        ...clientIpHeader(request),
      },
      body: bodyText,
      cache: "no-store",
      signal: request.signal,
    });
    const headers = new Headers();
    headers.set("content-type", upstream.headers.get("content-type") || "application/json");
    headers.set("cache-control", upstream.headers.get("cache-control") || "no-store");
    const buffering = upstream.headers.get("x-accel-buffering");
    if (buffering) headers.set("x-accel-buffering", buffering);
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return Response.json({ detail: "The AI Council API could not be reached from the web server." }, { status: 502 });
  }
}

export async function OPTIONS() {
  return new Response(null, { status: 204 });
}
