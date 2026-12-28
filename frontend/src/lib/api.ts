/**
 * Browser-side calls. The browser only ever talks to this front end's own origin:
 * `/api/v1/...` and `/api/health` are route handlers that forward to the backend on
 * the server (src/lib/server/proxy.ts), so no backend address or key reaches the
 * browser.
 */
import type { ErrorResponse } from "./types";

export interface ErrorDetail {
  field?: string | null;
  message: string;
}

/** The backend's error format (`{error: {code, message, details}, request_id}`), or a
 * network problem between the browser and the front end. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: ErrorDetail[];
  readonly requestId: string | null;

  constructor(
    code: string,
    message: string,
    status: number,
    details: ErrorDetail[] = [],
    requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
    this.requestId = requestId;
  }
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  if (error instanceof DOMException && error.name === "AbortError") {
    return new ApiError("cancelled", "The request was cancelled.", 0);
  }
  const message = error instanceof Error ? error.message : String(error);
  return new ApiError(
    "network_error",
    `Could not reach the VaxReach server (${message}).`,
    0,
  );
}

/** Builds an ApiError from a failed response, whatever its body. */
export async function errorFromResponse(response: Response): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id");
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // not JSON
  }
  const err = (body as ErrorResponse | null)?.error;
  if (err && typeof err.code === "string") {
    return new ApiError(
      err.code,
      err.message,
      response.status,
      (err.details ?? []).map((d) => ({ field: d.field, message: d.message })),
      (body as ErrorResponse).request_id ?? requestId,
    );
  }
  // FastAPI's own 422 format, in case a route returns it.
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (Array.isArray(detail)) {
    return new ApiError(
      "validation_error",
      "The request was not valid.",
      response.status,
      detail.map((d: { loc?: unknown[]; msg?: string }) => ({
        field: Array.isArray(d.loc) ? d.loc.join(".") : null,
        message: d.msg ?? String(d),
      })),
      requestId,
    );
  }
  return new ApiError(
    `http_${response.status}`,
    `The server answered ${response.status} ${response.statusText}.`.trim(),
    response.status,
    [],
    requestId,
  );
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
      cache: "no-store",
    });
  } catch (error) {
    throw toApiError(error);
  }
  if (!response.ok) throw await errorFromResponse(response);
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => apiFetch<T>(path, { signal }),
  post: <T>(path: string, body: unknown, signal?: AbortSignal) =>
    apiFetch<T>(path, { method: "POST", body: JSON.stringify(body), signal }),
  patch: <T>(path: string, body: unknown, signal?: AbortSignal) =>
    apiFetch<T>(path, { method: "PATCH", body: JSON.stringify(body), signal }),
};
