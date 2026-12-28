"use client";

import { useCallback, useEffect, useReducer, useRef } from "react";

import { ApiError, toApiError } from "@/lib/api";
import { streamAgentChat, type ChatRequest } from "@/lib/sse";
import type { AgentEvent, AgentResult, Answers } from "@/lib/types";
import type { PredictionView } from "../prediction-card";

/** The resident the next message is about: a sample profile or questionnaire answers. */
export type AttachedResident =
  | { kind: "profile"; id: string; name: string; summary: string }
  | { kind: "questionnaire"; answers: Answers; answered: number };

export interface SerializedError {
  code: string;
  message: string;
  status: number;
  details: { field?: string | null; message: string }[];
  requestId: string | null;
}

export interface Turn {
  id: string;
  message: string;
  attached: AttachedResident | null;
  status: "streaming" | "done" | "error" | "interrupted";
  /** Trace events as they arrived (tokens and the final result are kept apart). */
  events: AgentEvent[];
  tokens: string;
  result: AgentResult | null;
  error: SerializedError | null;
  startedAt: number;
  endedAt: number | null;
  runId: string | null;
}

export type PanelTab = "prediction" | "evidence" | "actions" | "checks";

export interface WorkbenchState {
  hydrated: boolean;
  sessionId: string | null;
  turns: Turn[];
  attached: AttachedResident | null;
  /** The latest prediction made with the "Score" button (no agent needed). */
  scored: PredictionView | null;
  selectedTurnId: string | null;
  tab: PanelTab;
  highlight: { n: number; key: number } | null;
  /** Set when a different resident is attached in the middle of a conversation. */
  switchPrompt: boolean;
}

type Action =
  | { type: "hydrate"; saved: Partial<WorkbenchState> | null }
  | { type: "attach"; resident: AttachedResident | null }
  | { type: "dismissSwitch" }
  | { type: "newConversation" }
  | { type: "scored"; view: PredictionView | null }
  | { type: "turnStarted"; turn: Turn }
  | { type: "event"; id: string; event: AgentEvent }
  | { type: "turnFailed"; id: string; error: SerializedError }
  | { type: "turnEnded"; id: string }
  | { type: "select"; id: string | null; tab?: PanelTab }
  | { type: "tab"; tab: PanelTab }
  | { type: "cite"; id: string; n: number };

const STORAGE_KEY = "vaxreach.workbench.v1";

export function serializeError(e: ApiError): SerializedError {
  return { code: e.code, message: e.message, status: e.status, details: e.details, requestId: e.requestId };
}

export function deserializeError(e: SerializedError): ApiError {
  return new ApiError(e.code, e.message, e.status, e.details, e.requestId);
}

function sameResident(a: AttachedResident | null, b: AttachedResident | null): boolean {
  if (!a || !b) return a === b;
  if (a.kind === "profile" && b.kind === "profile") return a.id === b.id;
  if (a.kind === "questionnaire" && b.kind === "questionnaire")
    return JSON.stringify(a.answers) === JSON.stringify(b.answers);
  return false;
}

function updateTurn(state: WorkbenchState, id: string, f: (t: Turn) => Turn): WorkbenchState {
  return { ...state, turns: state.turns.map((t) => (t.id === id ? f(t) : t)) };
}

function reducer(state: WorkbenchState, action: Action): WorkbenchState {
  switch (action.type) {
    case "hydrate": {
      const saved = action.saved ?? {};
      const turns = (saved.turns ?? []).map((t) =>
        t.status === "streaming" ? { ...t, status: "interrupted" as const, endedAt: t.endedAt ?? Date.now() } : t,
      );
      return {
        ...state,
        hydrated: true,
        sessionId: saved.sessionId ?? null,
        turns,
        attached: saved.attached ?? null,
        selectedTurnId: turns.at(-1)?.id ?? null,
      };
    }
    case "attach": {
      const lastAttached = [...state.turns].reverse().find((t) => t.attached)?.attached ?? null;
      const switching =
        state.turns.length > 0 && action.resident !== null && lastAttached !== null && !sameResident(lastAttached, action.resident);
      return { ...state, attached: action.resident, switchPrompt: switching, scored: sameResident(state.attached, action.resident) ? state.scored : null };
    }
    case "dismissSwitch":
      return { ...state, switchPrompt: false };
    case "newConversation":
      return { ...state, sessionId: null, turns: [], selectedTurnId: null, switchPrompt: false, highlight: null, tab: "prediction" };
    case "scored":
      return { ...state, scored: action.view, tab: action.view ? "prediction" : state.tab, selectedTurnId: action.view ? null : state.selectedTurnId };
    case "turnStarted":
      return { ...state, turns: [...state.turns, action.turn], selectedTurnId: action.turn.id, switchPrompt: false, highlight: null };
    case "event": {
      const e = action.event;
      let next = state;
      if (e.type === "start") next = { ...state, sessionId: e.session_id };
      next = updateTurn(next, action.id, (t) => {
        if (e.type === "start") return { ...t, runId: e.run_id };
        if (e.type === "token") return { ...t, tokens: t.tokens + e.text };
        if (e.type === "final") return { ...t, result: e.result, status: "done", endedAt: Date.now() };
        return { ...t, events: [...t.events, e] };
      });
      // The prediction arrives with the prediction tool's result (about 2 s in):
      // show its card right away instead of at the end of the run.
      if (e.type === "tool_result" && e.risk_assessment && next.selectedTurnId === action.id) next = { ...next, tab: "prediction" };
      if (e.type === "final") {
        const tab: PanelTab = e.result.risk_assessment ? "prediction" : (e.result.citations?.length ?? 0) > 0 ? "evidence" : "checks";
        next = { ...next, sessionId: e.result.session_id, tab: next.selectedTurnId === action.id ? tab : next.tab };
      }
      return next;
    }
    case "turnFailed":
      return updateTurn(state, action.id, (t) => ({ ...t, status: "error", error: action.error, endedAt: Date.now() }));
    case "turnEnded":
      return updateTurn(state, action.id, (t) =>
        t.status === "streaming"
          ? {
              ...t,
              status: "error",
              endedAt: Date.now(),
              error: { code: "stream_ended", message: "The connection closed before the result arrived.", status: 0, details: [], requestId: null },
            }
          : t,
      );
    case "select":
      return { ...state, selectedTurnId: action.id, tab: action.tab ?? state.tab };
    case "tab":
      return { ...state, tab: action.tab };
    case "cite":
      return { ...state, selectedTurnId: action.id, tab: "evidence", highlight: { n: action.n, key: Date.now() } };
  }
}

const INITIAL: WorkbenchState = {
  hydrated: false,
  sessionId: null,
  turns: [],
  attached: null,
  scored: null,
  selectedTurnId: null,
  tab: "prediction",
  highlight: null,
  switchPrompt: false,
};

function load(): Partial<WorkbenchState> | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Partial<WorkbenchState>) : null;
  } catch {
    return null;
  }
}

function save(state: WorkbenchState) {
  try {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ sessionId: state.sessionId, turns: state.turns.slice(-20), attached: state.attached }),
    );
  } catch {
    // storage full or blocked: the conversation simply is not remembered
  }
}

let counter = 0;

export function useWorkbench() {
  const [state, dispatch] = useReducer(reducer, INITIAL);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    dispatch({ type: "hydrate", saved: load() });
  }, []);

  useEffect(() => {
    if (state.hydrated) save(state);
  }, [state]);

  useEffect(() => () => abort.current?.abort(), []);

  const send = useCallback(
    async (message: string) => {
      const text = message.trim();
      if (!text) return;
      const id = `turn_${Date.now()}_${counter++}`;
      const attached = state.attached;
      dispatch({
        type: "turnStarted",
        turn: {
          id,
          message: text,
          attached,
          status: "streaming",
          events: [],
          tokens: "",
          result: null,
          error: null,
          startedAt: Date.now(),
          endedAt: null,
          runId: null,
        },
      });
      const body: ChatRequest = { message: text, session_id: state.sessionId };
      if (attached?.kind === "profile") body.profile_id = attached.id;
      if (attached?.kind === "questionnaire") body.profile = attached.answers;
      const controller = new AbortController();
      abort.current = controller;
      try {
        await streamAgentChat(body, (event) => dispatch({ type: "event", id, event }), controller.signal);
        dispatch({ type: "turnEnded", id });
      } catch (e) {
        const err = toApiError(e);
        dispatch({
          type: "turnFailed",
          id,
          error:
            err.code === "cancelled"
              ? { ...serializeError(err), message: "Stopped. The backend may still finish and save this run; see History." }
              : serializeError(err),
        });
      } finally {
        if (abort.current === controller) abort.current = null;
      }
    },
    [state.attached, state.sessionId],
  );

  const stop = useCallback(() => abort.current?.abort(), []);

  return { state, dispatch, send, stop };
}

export type WorkbenchDispatch = ReturnType<typeof useWorkbench>["dispatch"];
