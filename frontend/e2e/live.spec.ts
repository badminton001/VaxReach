import { expect, test } from "@playwright/test";

// Against a real backend (manual runs, see playwright.config.ts). Both tests create
// records in the backend's database, like any use of the workbench.

test.describe("with the language-model key", () => {
  // E2E_LIVE=1 npm run test:e2e:live
  test.skip(!process.env.E2E_LIVE || !!process.env.E2E_NO_LLM_KEY, "set E2E_LIVE=1 with the backend running and keys configured");

  test("P-003: live trace while waiting, then cited answer, saved plan and task, files", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("button", { name: /All features available/ })).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: /P-003/ }).click();
    await page
      .getByLabel("Message to the agent")
      .fill("Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday.");
    await page.getByRole("button", { name: "Send" }).click();
    const chat = page.getByRole("region", { name: "Conversation" });

    // While the agent works, the trace appears step by step with the elapsed time.
    await expect(chat.getByText("Working", { exact: true })).toBeVisible();
    await expect(chat.getByText("Predicting the likelihood of vaccinating", { exact: true })).toBeVisible({ timeout: 30_000 });
    // The prediction card appears as soon as the prediction tool returns, before the result.
    const panel = page.getByRole("region", { name: "Result details" });
    await expect(panel.getByText("High priority").first()).toBeVisible({ timeout: 30_000 });
    await expect(chat.getByRole("link", { name: "Plan saved" })).toHaveCount(0);
    await expect(chat.getByText(/Searching guidance: /).first()).toBeVisible({ timeout: 60_000 });

    // The result.
    await expect(chat.getByRole("link", { name: "Plan saved" })).toBeVisible({ timeout: 180_000 });
    await expect(chat.getByRole("link", { name: /Follow-up: Nurse Lee/ })).toBeVisible();

    // Every citation button (answer, talking points, recommended actions) opens its passage.
    const cites = chat.getByRole("button", { name: /^Citation \d+:/ });
    const count = await cites.count();
    expect(count).toBeGreaterThan(0);
    for (let i = 0; i < count; i++) {
      const n = Number(/^Citation (\d+):/.exec((await cites.nth(i).getAttribute("aria-label"))!)![1]);
      await cites.nth(i).click();
      await expect(panel.locator(`li[id$="-${n}"]`)).toHaveClass(/border-amber-300/);
    }

    // Both files download through the front end.
    await panel.getByRole("tab", { name: /Actions/ }).click();
    for (const pattern of [/\.pdf/, /\.ics/]) {
      const download = page.waitForEvent("download");
      await panel.getByRole("link", { name: pattern }).click();
      const file = await download;
      expect(file.suggestedFilename()).toMatch(pattern);
    }

    // Close the loop: the follow-up task is marked done on the board and saved.
    const followUp = chat.getByRole("link", { name: /Follow-up: Nurse Lee/ });
    const taskId = decodeURIComponent((await followUp.getAttribute("href"))!.split("#")[1]);
    await followUp.click();
    const card = page.locator(`li[id="${taskId}"]`);
    await card.getByRole("button", { name: /done$/ }).click();
    const closed = page.getByRole("region", { name: "Closed tasks" });
    await expect(closed.getByRole("button", { name: /Closed tasks \(\d+\)/ })).toBeVisible();
    const stored = await (await page.request.get(`/api/v1/followup-tasks/${taskId}`)).json();
    expect(stored.status).toBe("done");
    expect(stored.status_history.at(-1).status).toBe("done");
  });
});

test.describe("without the language-model key", () => {
  // Backend started with an empty DEEPSEEK_API_KEY, e.g. on port 8001:
  // E2E_NO_LLM_KEY=1 E2E_BACKEND_URL=http://127.0.0.1:8001 E2E_PORT=3200 npm run test:e2e:live
  test.skip(!process.env.E2E_NO_LLM_KEY, "set E2E_NO_LLM_KEY=1 and point E2E_BACKEND_URL at a backend without the LLM key");

  test("prediction, model page and history work; the agent and Q&A show the backend's reason", async ({ page }) => {
    await page.goto("/");
    const status = page.getByRole("button", { name: /feature\(s\) unavailable/ });
    await expect(status).toBeVisible({ timeout: 30_000 });
    // The agent entry is greyed out with the backend's own explanation.
    await expect(page.getByLabel("Message to the agent")).toBeDisabled();
    await expect(page.getByRole("region", { name: "Conversation" }).getByText(/DEEPSEEK_API_KEY/)).toBeVisible();
    // Prediction works.
    await page.getByRole("button", { name: /P-003/ }).click();
    await page.getByRole("button", { name: "Score this resident" }).click();
    await expect(page.getByRole("region", { name: "Result details" }).getByText("High priority").first()).toBeVisible();
    // History and the model page work.
    await page.goto("/history");
    await expect(page.getByRole("table")).toBeVisible();
    await page.goto("/model");
    await expect(page.getByText("ROC-AUC")).toBeVisible();
    // Q&A is greyed out; search-only mode is offered when the embedding key is there.
    await page.goto("/knowledge");
    await expect(page.getByRole("tab", { name: /Answer with citations/ })).toBeDisabled();
    await expect(page.getByText(/DEEPSEEK_API_KEY/).first()).toBeVisible();
  });
});
