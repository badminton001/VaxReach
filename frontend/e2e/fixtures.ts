import fs from "node:fs";
import path from "node:path";

import type { Page, Route } from "@playwright/test";

import type { AgentResult } from "../src/lib/types";

const DIR = path.join(__dirname, "fixtures");

export const read = (name: string) => fs.readFileSync(path.join(DIR, name), "utf8");
const json = <T = unknown>(name: string) => JSON.parse(read(name)) as T;

/** Recorded responses of the real backend (see e2e/fixtures/README.md). */
export const fixtures = {
  health: json<Record<string, unknown>>("health.json"),
  modelInfo: json("model-info.json"),
  profiles: json("profiles.json"),
  predictP003: json<{ probability: number }>("predict-p003.json"),
  batchSamples: json<{ items: { id: string; ok: boolean; prediction: { probability: number; risk_tier: string } | null }[] }>(
    "predict-batch-samples.json",
  ),
  chatP003: read("p003-chat.sse"),
};

/** The `final` result inside the recorded stream. */
export function recordedFinal(): AgentResult {
  // Each block is "id: n", "event: <type>", "data: {...}".
  const block = fixtures.chatP003
    .replace(/\r\n?/g, "\n")
    .split("\n\n")
    .find((b) => b.split("\n").includes("event: final"));
  if (!block) throw new Error("the recording has no final event");
  const data = block.split("\n").find((l) => l.startsWith("data: "))!.slice(6);
  return (JSON.parse(data) as { result: AgentResult }).result;
}

export function healthWithout(names: string[], reason: string) {
  const h = structuredClone(fixtures.health) as { capabilities: Record<string, { available: boolean; reason: string | null }> };
  for (const n of names) h.capabilities[n] = { available: false, reason };
  return h;
}

interface Overrides {
  health?: unknown;
  healthStatus?: number;
  chat?: (route: Route) => Promise<void>;
}

/** Answers every backend call of the browser from the recordings. */
export async function mockBackend(page: Page, o: Overrides = {}) {
  await page.route("**/api/health", (r) => r.fulfill({ status: o.healthStatus ?? 200, json: o.health ?? fixtures.health }));
  await page.route("**/api/v1/model/info", (r) => r.fulfill({ json: fixtures.modelInfo }));
  await page.route("**/api/v1/profiles", (r) => r.fulfill({ json: fixtures.profiles }));
  await page.route("**/api/v1/profiles/*/predict", (r) => r.fulfill({ json: fixtures.predictP003 }));
  await page.route("**/api/v1/predict/batch", (r) => r.fulfill({ json: fixtures.batchSamples }));
  await page.route(
    "**/api/v1/agent/chat",
    o.chat ??
      ((r) =>
        r.fulfill({
          status: 200,
          headers: { "content-type": "text/event-stream; charset=utf-8", "x-request-id": "recorded" },
          body: fixtures.chatP003,
        })),
  );
  await page.route("**/api/v1/files/*", (r) =>
    r.fulfill({
      status: 200,
      headers: { "content-type": "application/pdf", "content-disposition": 'attachment; filename="vaxreach-brief.pdf"' },
      body: "%PDF-1.3 recorded",
    }),
  );
}
