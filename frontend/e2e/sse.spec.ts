import { expect, test } from "@playwright/test";

import { SseParser } from "../src/lib/sse";
import { fixtures } from "./fixtures";

// The stream arrives in arbitrary pieces; the parser must give the same events
// however it is cut (no browser needed).
test("the SSE parser yields the same events whatever the chunk boundaries", () => {
  const text = fixtures.chatP003;
  const whole = new SseParser();
  const expected = [...whole.push(text), ...whole.flush()];
  expect(expected[0].type).toBe("start");
  expect(expected.at(-1)!.type).toBe("final");

  for (const size of [1, 7, 64, 500]) {
    const parser = new SseParser();
    const got = [];
    for (let i = 0; i < text.length; i += size) got.push(...parser.push(text.slice(i, i + size)));
    got.push(...parser.flush());
    expect(got).toEqual(expected);
  }
  // Windows line endings and a keep-alive comment are tolerated.
  const parser = new SseParser();
  const crlf = [...parser.push(": keep-alive\r\n\r\n" + text.replace(/\n/g, "\r\n")), ...parser.flush()];
  expect(crlf).toEqual(expected);
});
