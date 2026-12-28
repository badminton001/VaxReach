/**
 * Passing a resident from another page to the workbench ("Plan outreach" on the
 * Prioritise page). The resident - and the score that page already computed - are put
 * in session storage and the workbench attaches them once on load; nothing is kept
 * after that. The score was made by the batch endpoint, which stores nothing, so the
 * workbench shows it without writing a new prediction record.
 */
import type { PredictionView } from "@/components/prediction-card";
import type { AttachedResident } from "@/components/workbench/state";

const KEY = "vaxreach.handoff.v2";

export interface Handoff {
  resident: AttachedResident;
  prediction: PredictionView | null;
}

export function handOff(resident: AttachedResident, prediction: PredictionView | null = null): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify({ resident, prediction } satisfies Handoff));
  } catch {
    // storage blocked: the workbench opens without the resident
  }
}

export function takeHandoff(): Handoff | null {
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (!raw) return null;
    window.sessionStorage.removeItem(KEY);
    const parsed = JSON.parse(raw) as Partial<Handoff>;
    return parsed.resident ? { resident: parsed.resident, prediction: parsed.prediction ?? null } : null;
  } catch {
    return null;
  }
}
