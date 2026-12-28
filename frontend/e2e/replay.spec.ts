import { expect, test } from "@playwright/test";

import { fixtures, healthWithout, mockBackend, recordedFinal } from "./fixtures";

const MESSAGE = "Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday.";

test("the P-003 outreach flow: trace, answer, clickable citations, actions and checks", async ({ page }) => {
  const final = recordedFinal();
  await mockBackend(page);
  await page.goto("/");

  // 1. Attach and score the resident (the prediction works without the agent).
  await page.getByRole("button", { name: /P-003/ }).click();
  await expect(page.getByText(/Attached:/)).toContainText("P-003");
  await page.getByRole("button", { name: "Score this resident" }).click();
  const panel = page.getByRole("region", { name: "Result details" });
  // .first(): the large probability comes before the bar's tier marks (30 %, 60 %) in the card.
  await expect(panel.getByText(`${Math.round(fixtures.predictP003.probability * 100)}%`, { exact: true }).first()).toBeVisible();

  // 2. Ask the agent.
  await page.getByLabel("Message to the agent").fill(MESSAGE);
  await page.getByLabel("Message to the agent").press("Enter");
  const chat = page.getByRole("region", { name: "Conversation" });
  await expect(chat.getByText(MESSAGE)).toBeVisible();

  // 3. The result: answer, talking points, actions summary.
  await expect(chat.getByText(final.answer.split("[")[0].trim().slice(0, 60))).toBeVisible();
  await expect(chat.getByText("Talking points", { exact: true })).toBeVisible();
  await expect(chat.getByRole("link", { name: "Plan saved" })).toBeVisible();
  await expect(chat.getByRole("link", { name: /Follow-up: Nurse Lee/ })).toBeVisible();

  // 4. The reasoning trace, with every tool call.
  await chat.getByRole("button", { name: /Reasoning trace/ }).click();
  await expect(chat.getByText("Predicting the likelihood of vaccinating")).toBeVisible();
  // As many searches as the recorded run made (four by the model, plus the timing guidance
  // the ensure step adds).
  const searches = (fixtures.chatP003.match(/"type": "tool_call"[^\n]*"name": "search_guidance"/g) ?? []).length;
  expect(searches).toBeGreaterThanOrEqual(4);
  await expect(chat.getByText(/Searching guidance: /)).toHaveCount(searches);
  await expect(chat.getByText("Saving the outreach plan")).toBeVisible();

  // 5. Every [n] in the answer, the talking points and the recommended actions opens its passage.
  const cites = chat.getByRole("button", { name: /^Citation \d+:/ });
  const count = await cites.count();
  expect(count).toBeGreaterThan(0);
  for (let i = 0; i < count; i++) {
    const label = (await cites.nth(i).getAttribute("aria-label"))!;
    const n = Number(/^Citation (\d+):/.exec(label)![1]);
    await cites.nth(i).click();
    await expect(panel.getByRole("tab", { name: /Evidence/ })).toHaveAttribute("aria-selected", "true");
    const item = panel.locator(`li[id$="-${n}"]`);
    await expect(item).toContainText(final.citations![n - 1].title);
    await expect(item).toHaveClass(/border-amber-300/);
  }

  // 6. Actions: each action with who did it, the task and both files.
  await panel.getByRole("tab", { name: /Actions/ }).click();
  for (const f of final.records.files ?? []) {
    await expect(panel.getByRole("link", { name: new RegExp(f.filename) })).toHaveAttribute("href", f.url);
  }
  const download = page.waitForEvent("download");
  await panel.getByRole("link", { name: /\.pdf/ }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);

  // 7. Checks: the reliability measures are shown.
  await panel.getByRole("tab", { name: /Checks/ }).click();
  await expect(panel.getByText("Citation numbers")).toBeVisible();
  await expect(panel.getByText(/None: the model chose every tool itself/)).toBeVisible();
});

test("without an LLM key the agent is greyed out with the backend's reason; prediction still works", async ({ page }) => {
  const reason = "The language model provider 'deepseek' needs the environment variable DEEPSEEK_API_KEY.";
  await mockBackend(page, { health: healthWithout(["agent", "qa"], reason) });
  await page.goto("/");
  await expect(page.getByLabel("Message to the agent")).toBeDisabled();
  await expect(page.getByText(reason).first()).toBeVisible();
  await page.getByRole("button", { name: /P-003/ }).click();
  await page.getByRole("button", { name: "Score this resident" }).click();
  await expect(page.getByRole("region", { name: "Result details" }).getByText("High priority").first()).toBeVisible();

  await page.goto("/knowledge");
  await expect(page.getByRole("tab", { name: /Answer with citations/ })).toBeDisabled();
  await expect(page.getByRole("tab", { name: /Search only/ })).toHaveAttribute("aria-selected", "true");
});

test("the navigation fits at every width, also with features unavailable", async ({ page }) => {
  const reason = "The language model provider 'deepseek' needs the environment variable DEEPSEEK_API_KEY.";
  await mockBackend(page, { health: healthWithout(["agent", "qa"], reason) });
  const labels = ["Prioritise", "Workbench", "History", "Follow-ups", "Knowledge base", "Model & data"];
  const header = page.getByRole("banner");
  for (const width of [375, 768, 1024, 1200, 1280, 1366, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/model");
    // The badge shows the degraded state (spelled out for screen readers at every width).
    await expect(header.getByRole("button", { name: /2 feature\(s\) unavailable/ })).toBeVisible();
    const menu = header.getByRole("button", { name: /open the menu/ });
    if (await menu.isVisible()) await menu.click();
    const nav = header.getByRole("navigation", { name: "Main" });
    // Nothing scrolls sideways: the page, the header or the row of links.
    for (const box of [page.locator("html"), header, nav]) {
      const [scroll, client] = await box.evaluate((e) => [e.scrollWidth, e.clientWidth]);
      expect(scroll, `${width} px`).toBeLessThanOrEqual(client);
    }
    // Every entry is inside the window, in full.
    for (const label of labels) await expect(nav.getByRole("link", { name: label, exact: true })).toBeInViewport({ ratio: 1 });
    if (width === 1200) await expect(menu).toBeHidden();
  }
});

test("a backend error is shown with its code, the missing variable and the request ID", async ({ page }) => {
  await mockBackend(page, {
    chat: (r) =>
      r.fulfill({
        status: 503,
        headers: { "x-request-id": "req-abc123" },
        json: {
          error: {
            code: "provider_not_configured",
            message: "The language model provider is not configured.",
            details: [{ field: "DEEPSEEK_API_KEY", message: "Set this environment variable." }],
          },
          request_id: "req-abc123",
        },
      }),
  });
  await page.goto("/");
  await page.getByLabel("Message to the agent").fill("Can the flu shot give you the flu?");
  await page.getByRole("button", { name: "Send" }).click();
  const alert = page.getByRole("region", { name: "Conversation" }).getByRole("alert");
  await expect(alert).toContainText("provider_not_configured");
  await expect(alert).toContainText("DEEPSEEK_API_KEY");
  await expect(alert).toContainText("req-abc123");
  await expect(alert.getByRole("button", { name: "Try again" })).toBeVisible();
});

test("an unreachable backend is reported in the header and the panels", async ({ page }) => {
  const down = {
    error: { code: "backend_unreachable", message: "The VaxReach backend cannot be reached.", details: [] },
    request_id: null,
  };
  await page.route("**/api/**", (r) => r.fulfill({ status: 502, json: down }));
  await page.goto("/");
  await expect(page.getByRole("button", { name: /Backend unreachable/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Resident" }).getByRole("alert")).toContainText("backend_unreachable");
  await expect(page.getByLabel("Message to the agent")).toBeDisabled();
});

/** The recorded stream, cut right after the prediction tool's result event. */
function splitAfterPrediction(sse: string): [string, string] {
  const text = sse.replace(/\r\n?/g, "\n");
  const marker = text.search(/event: tool_result\ndata: \{[^\n]*"name": "predict_vaccination"/);
  if (marker < 0) throw new Error("the recording has no prediction result");
  const end = text.indexOf("\n\n", marker) + 2;
  return [text.slice(0, end), text.slice(end)];
}

test("the prediction card appears when the prediction tool returns, before the answer", async ({ page }) => {
  const final = recordedFinal();
  const [head, tail] = splitAfterPrediction(fixtures.chatP003);
  await mockBackend(page);
  // Stream the recording in two parts: everything up to the prediction tool's result,
  // then (when the test says so) the rest of the run. route.fulfill cannot stream, so
  // the page's fetch is replaced for this one request.
  await page.addInitScript(
    ({ head, tail }) => {
      const original = window.fetch.bind(window);
      let release = () => {};
      const gate = new Promise<void>((resolve) => (release = resolve));
      (window as unknown as { releaseStream: () => void }).releaseStream = () => release();
      window.fetch = async (input, init) => {
        const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
        if (!url.includes("/api/v1/agent/chat")) return original(input, init);
        const encoder = new TextEncoder();
        const body = new ReadableStream<Uint8Array>({
          async start(controller) {
            controller.enqueue(encoder.encode(head));
            await gate;
            controller.enqueue(encoder.encode(tail));
            controller.close();
          },
        });
        return new Response(body, { status: 200, headers: { "content-type": "text/event-stream; charset=utf-8", "x-request-id": "recorded" } });
      };
    },
    { head, tail },
  );
  await page.goto("/");
  await page.getByRole("button", { name: /P-003/ }).click();
  const panel = page.getByRole("region", { name: "Result details" });
  await expect(panel.getByText("No prediction yet")).toBeVisible();

  await page.getByLabel("Message to the agent").fill(MESSAGE);
  await page.getByRole("button", { name: "Send" }).click();
  const chat = page.getByRole("region", { name: "Conversation" });

  // Paused right after the prediction: the run is still working, no answer yet, but
  // the prediction card is already there.
  await expect(chat.getByText("Working", { exact: true })).toBeVisible();
  const percent = `${Math.round(final.risk_assessment!.probability * 100)}%`;
  await expect(panel.getByText(percent, { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("High priority").first()).toBeVisible();
  await expect(panel.getByText("No prediction yet")).toHaveCount(0);
  await expect(chat.getByText("Talking points", { exact: true })).toHaveCount(0);

  // The rest of the run arrives: the answer, with the same prediction.
  await page.evaluate(() => (window as unknown as { releaseStream: () => void }).releaseStream());
  await expect(chat.getByText("Talking points", { exact: true })).toBeVisible();
  await expect(chat.getByText("Working", { exact: true })).toHaveCount(0);
  await expect(panel.getByText(percent, { exact: true }).first()).toBeVisible();
});

test("a follow-up task can be marked done on the board, and reopened", async ({ page }) => {
  const final = recordedFinal();
  const brief = final.records.followup_task!;
  const task = {
    id: final.records.followup_task_id!,
    created_at: "2026-11-18T06:24:00Z",
    run_id: final.run_id,
    session_id: final.session_id,
    profile_id: "P-003",
    plan_id: final.records.outreach_plan_id,
    risk_tier: final.risk_assessment!.risk_tier,
    owner: brief.owner,
    due_date: brief.due_date,
    description: brief.description,
    status: "open",
    updated_at: null,
    status_history: [] as { status: string; at: string }[],
  };
  const sent: unknown[] = [];
  await mockBackend(page);
  await page.route("**/api/v1/agent/runs?*", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/v1/followup-tasks?*", (r) => r.fulfill({ json: [task] }));
  await page.route("**/api/v1/followup-tasks/*", async (r) => {
    if (r.request().method() !== "PATCH") return r.fallback();
    const body = r.request().postDataJSON() as { status: string };
    sent.push(body);
    const at = `2026-11-23T09:0${sent.length}:00Z`;
    task.status = body.status;
    task.updated_at = at as never;
    task.status_history = [...task.status_history, { status: body.status, at }];
    await r.fulfill({ json: task });
  });

  await page.goto("/tasks");
  const card = page.locator(`li[id="${task.id}"]`);
  await expect(card).toContainText(brief.owner);
  await card.getByRole("button", { name: /done$/ }).click();

  const closed = page.getByRole("region", { name: "Closed tasks" });
  await expect(closed.getByRole("button", { name: /Closed tasks \(1\)/ })).toBeVisible();
  await closed.getByRole("button", { name: /Closed tasks/ }).click();
  await expect(closed.getByText("Done", { exact: true })).toBeVisible();
  await expect(closed).toContainText(brief.owner);
  await expect(page.getByRole("region", { name: "Overdue" }).or(page.getByRole("region", { name: "Later" })).getByText(brief.description)).toHaveCount(0);
  expect(sent).toEqual([{ status: "done" }]);

  await closed.getByRole("button", { name: /^Reopen/ }).click();
  await expect(page.locator(`li[id="${task.id}"]`).getByRole("button", { name: /done$/ })).toBeVisible();
  expect(sent).toEqual([{ status: "done" }, { status: "open" }]);
});

test("the Prioritise page ranks the sample residents and hands one to the workbench", async ({ page }) => {
  const scored = fixtures.batchSamples.items
    .filter((i) => i.ok && i.prediction)
    .sort((a, b) => a.prediction!.probability - b.prediction!.probability);
  const sent: unknown[] = [];
  await mockBackend(page);
  await page.route("**/api/v1/predict/batch", async (r) => {
    sent.push(r.request().postDataJSON());
    await r.fulfill({ json: fixtures.batchSamples });
  });

  await page.goto("/prioritise");
  const table = page.getByRole("table");
  const rows = table.locator("tbody tr");
  await expect(rows).toHaveCount(scored.length);
  // Ranked from the least to the most likely to vaccinate.
  await expect(rows.first()).toContainText(scored[0].id);
  await expect(rows.first()).toContainText(`${Math.round(scored[0].prediction!.probability * 100)}%`);
  await expect(rows.last()).toContainText(scored.at(-1)!.id);
  // One batch request with every sample resident's answers (and their explanations, for the
  // hand-over to the workbench); no agent call.
  expect(sent).toHaveLength(1);
  expect((sent[0] as { items: unknown[] }).items).toHaveLength(fixtures.batchSamples.items.length);
  expect((sent[0] as { include_explanations?: boolean }).include_explanations).toBe(true);

  // The tier filter.
  const high = scored.filter((i) => i.prediction!.risk_tier === "high_priority").length;
  await page.getByRole("button", { name: new RegExp(`^High priority · ${high}$`) }).click();
  await expect(rows).toHaveCount(high);

  // "Plan outreach" opens the workbench with that resident attached and the score the page
  // already computed shown: no "Score" click, no new prediction request.
  const predictCalls: string[] = [];
  page.on("request", (req) => {
    if (/\/api\/v1\/(predict|profiles\/[^/]+\/predict)$/.test(new URL(req.url()).pathname)) predictCalls.push(req.url());
  });
  await page.getByRole("button", { name: `Plan outreach for ${scored[0].id}` }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText(/Attached:/)).toContainText(scored[0].id);
  const details = page.getByRole("region", { name: "Result details" });
  await expect(details.getByText("Scored on the Prioritise page; not saved")).toBeVisible();
  await expect(details).toContainText(`${Math.round(scored[0].prediction!.probability * 100)}%`);
  await expect(details.getByText("Main factors")).toBeVisible();
  expect(predictCalls).toEqual([]);
});
