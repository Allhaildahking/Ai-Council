// The API only ever sees this web server as its caller, so rate limiting by
// "client address" would put every visitor in one bucket. We pass the visitor's
// address along in X-Council-Client-IP. The API honours that header only when
// the request also carries the gateway secret, and it re-validates the value.
//
// Spoofing this value can only move a caller between per-IP buckets. The
// per-account limits still apply to every signed-in request.
const IP_SHAPE = /^[0-9a-fA-F:.]{3,45}$/;

export function visitorIp(request: Request): string | null {
  const headers = request.headers;
  const candidate = (
    headers.get("cf-connecting-ip")
    || headers.get("x-real-ip")
    || (headers.get("x-forwarded-for") || "").split(",")[0]
    || ""
  ).trim();
  return IP_SHAPE.test(candidate) ? candidate : null;
}

export function clientIpHeader(request: Request): Record<string, string> {
  const ip = visitorIp(request);
  return ip ? { "x-council-client-ip": ip } : {};
}
