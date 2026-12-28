/**
 * The agent's streaming endpoint is `POST /api/v1/agent/chat`, so the browser's
 * EventSource (GET only) cannot be used: the response body is read with fetch and
 * parsed here. Event format: an `event:` line with the type and a `data:` line with
 * JSON that repeats it as `type`.
 */
import { errorFromResponse, toApiError } from "./api";
import type { AgentEvent, Answers } from "./types";

export interface ChatRequest {
  message: string;
  session_id?: string | null;
  profile_id?: string | null;
  profile?: Answers | null;
}

/** Incremental parser: feed text chunks, get complete events back. */
export class SseParser {
  private buffer = "";

  push(chunk: string): AgentEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const events: AgentEvent[] = [];
    let end = this.buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const event = parseBlock(block);
      if (event) events.push(event);
      end = this.buffer.indexOf("\n\n");
    }
    return events;
  }

  /** Whatever is left when the stream ends (a last event without a blank line). */
  flush(): AgentEvent[] {
    const rest = this.buffer.trim();
    this.buffer = "";
    const event = rest ? parseBlock(rest) : null;
    return event ? [event] : [];
  }
}

function parseBlock(block: string): AgentEvent | null {
  let type: string | null = null;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // comment / keep-alive
    if (line.startsWith("event:")) type = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
  }
  if (!data.length) return null;
  try {
    const parsed = JSON.parse(data.join("\n")) as AgentEvent;
    if (!parsed.type && type) (parsed as { type: string }).type = type;
    return parsed;
  } catch {
    return null;
  }
}

/**
 * Sends one chat request and calls `onEvent` for every event as it arrives. Errors
 * before the stream starts (503 provider_not_configured, 422, 404) are thrown as
 * ApiError; errors after it has started arrive as `error` events.
 */
export async function streamAgentChat(
  body: ChatRequest,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<{ requestId: string | null }> {
  let response: Response;
  try {
    response = await fetch("/api/v1/agent/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
      cache: "no-store",
    });
  } catch (error) {
    throw toApiError(error);
  }
  if (!response.ok || !response.body) throw await errorFromResponse(response);
  const requestId = response.headers.get("x-request-id");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const event of parser.push(value)) onEvent(event);
    }
    for (const event of parser.flush()) onEvent(event);
  } catch (error) {
    throw toApiError(error);
  } finally {
    reader.releaseLock();
  }
  return { requestId };
}
