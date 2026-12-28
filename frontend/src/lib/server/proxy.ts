import "server-only";

/**
 * Server-side forwarding of the browser's requests to the backend.
 *
 * - The backend address is read here, at request time, from BACKEND_URL (default
 *   http://localhost:8000; Compose sets http://backend:8000). It is never a
 *   NEXT_PUBLIC_ variable, so it is not compiled into browser code and one image works
 *   in any environment.
 * - Only a fixed set of headers is passed in each direction: Content-Type and
 *   Content-Disposition (file downloads), X-Request-ID (shown with errors so they can be
 *   matched with the backend's log), Cache-Control. Cookies are not forwarded.
 * - Streaming responses (the agent's text/event-stream) are passed through chunk by
 *   chunk, never buffered. The time limit for agent requests is longer than the
 *   backend's own AGENT_TIMEOUT_S, and a browser that disconnects cancels the
 *   request to the backend.
 */

const DEFAULT_BACKEND = "http://localhost:8000";
const REQUEST_HEADERS = ["content-type", "accept", "x-request-id", "last-event-id"];
const RESPONSE_HEADERS = ["content-type", "content-disposition", "x-request-id", "cache-control"];
const DEFAULT_TIMEOUT_MS = 60_000;

export function backendUrl(): string {
  const raw = (process.env.BACKEND_URL ?? "").trim() || DEFAULT_BACKEND;
  return raw.replace(/\/+$/, "");
}

/** The backend's AGENT_TIMEOUT_S (default 150 s) plus a margin for the final event. */
export function agentTimeoutMs(): number {
  const seconds = Number.parseFloat(process.env.AGENT_TIMEOUT_S ?? "");
  return ((Number.isFinite(seconds) && seconds > 0 ? seconds : 150) + 30) * 1000;
}

function errorJson(status: number, code: string, message: string, details: { field?: string; message: string }[] = []) {
  return Response.json({ error: { code, message, details }, request_id: null }, { status });
}

export async function forward(request: Request, path: string): Promise<Response> {
  // `path` is built from URL segments by the route handler; keep it inside the API.
  if (!path.startsWith("/") || path.split("/").some((s) => s === ".." || s === ".")) {
    return errorJson(400, "bad_path", "Invalid API path.");
  }
  const incoming = new URL(request.url);
  const target = `${backendUrl()}${path}${incoming.search}`;
  const isAgent = path.startsWith("/api/v1/agent/chat") || path.startsWith("/api/v1/agent/run");
  const timeoutMs = isAgent && request.method === "POST" ? agentTimeoutMs() : DEFAULT_TIMEOUT_MS;
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(timeoutMs)]);

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const hasBody = !["GET", "HEAD"].includes(request.method);

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      signal,
      redirect: "manual",
      cache: "no-store",
    });
  } catch (error) {
    if (request.signal.aborted) return new Response(null, { status: 499 });
    const timedOut = error instanceof DOMException && error.name === "TimeoutError";
    return timedOut
      ? errorJson(504, "backend_timeout", `The VaxReach backend did not answer within ${Math.round(timeoutMs / 1000)} s.`)
      : errorJson(
          502,
          "backend_unreachable",
          "The VaxReach backend cannot be reached. Check that it is running and that BACKEND_URL points to it.",
          [{ field: "BACKEND_URL", message: `The front end forwards to ${backendUrl()}.` }],
        );
  }

  const out = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  const length = upstream.headers.get("content-length");
  if (length && !upstream.headers.get("content-encoding")) out.set("content-length", length);
  if ((upstream.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
    out.set("Cache-Control", "no-cache, no-transform");
    out.set("X-Accel-Buffering", "no");
    out.delete("content-length");
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
}
