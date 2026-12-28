/** Display labels and small formatting helpers. */

export const TIER_LABEL: Record<string, string> = {
  high_priority: "High priority",
  medium_priority: "Medium priority",
  low_priority: "Low priority",
};

export const TIER_HINT: Record<string, string> = {
  high_priority: "Unlikely to vaccinate without outreach",
  medium_priority: "Could go either way",
  low_priority: "Likely to vaccinate; a reminder is enough",
};

export const LABEL_TEXT: Record<string, string> = {
  unlikely_to_vaccinate: "Unlikely to vaccinate",
  likely_to_vaccinate: "Likely to vaccinate",
};

export const BARRIER_LABEL: Record<string, string> = {
  doubts_effectiveness: "Doubts that the vaccine works",
  low_perceived_risk: "Sees little risk from flu",
  fears_side_effects: "Worried about side effects",
  no_doctor_recommendation: "No doctor's recommendation",
  access_barrier: "Access barrier (no insurance)",
  needs_reminder: "Needs a prompt",
};

export const INTENT_LABEL: Record<string, string> = {
  outreach_plan: "Outreach plan",
  risk_assessment: "Risk assessment",
  knowledge_question: "Knowledge question",
  needs_information: "Needs information",
  out_of_scope: "Out of scope",
};

export const CATEGORY_LABEL: Record<string, string> = {
  vaccine_facts: "Vaccine facts",
  communication: "Communication",
  interventions: "Interventions",
};

export const ACTION_LABEL: Record<string, string> = {
  save_outreach_plan: "Save outreach plan",
  create_followup_task: "Create follow-up task",
  create_pdf_brief: "PDF brief",
  create_calendar_file: "Calendar file (.ics)",
  cancel_followup_task: "Cancel the replaced follow-up",
  supersede_outreach_plan: "Mark earlier plan superseded",
};

export const NODE_LABEL: Record<string, string> = {
  understand: "Understanding the request",
  research: "Research",
  tools: "Tools",
  ensure: "Checking the evidence",
  compose: "Writing and checking citations",
  validate: "Validation",
  act: "Actions",
  act_tools: "Actions",
  finish: "Finished",
};

/** A human description of a tool call, e.g. "Search: Worried about side effects · facts". */
export function toolCallLabel(name: string, args: Record<string, unknown>): string {
  switch (name) {
    case "predict_vaccination":
      return "Predicting the likelihood of vaccinating";
    case "search_guidance": {
      const code = typeof args.barrier_code === "string" ? args.barrier_code : null;
      const evidence = args.evidence === "communication" ? "how to talk about it" : "facts";
      return `Searching guidance: ${code ? (BARRIER_LABEL[code] ?? code) : "general"} · ${evidence}`;
    }
    case "save_outreach_plan":
      return "Saving the outreach plan";
    case "create_followup_task":
      return `Creating a follow-up task${typeof args.owner === "string" ? ` for ${args.owner}` : ""}${
        typeof args.due_date === "string" ? ` on ${formatDate(args.due_date)}` : ""
      }`;
    case "create_pdf_brief":
      return "Generating the PDF brief";
    case "create_calendar_file":
      return "Generating the calendar file";
    case "cancel_followup_task":
      return "Cancelling the follow-up task this correction replaces";
    case "supersede_outreach_plan":
      return "Marking the earlier outreach plan as superseded";
    default:
      return name;
  }
}

export function percent(x: number | null | undefined, digits = 0): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "–";
  return `${(x * 100).toFixed(digits)}%`;
}

export function seconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–";
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  // A plain date (YYYY-MM-DD) is a calendar day: show it without a time-zone shift.
  const plain = /^\d{4}-\d{2}-\d{2}$/.test(iso);
  const date = new Date(plain ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-GB", {
    weekday: plain ? "short" : undefined,
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function cn(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

/** Today's date in the browser, as YYYY-MM-DD. */
export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
