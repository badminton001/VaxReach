"use client";

import { useEffect, useMemo, useRef } from "react";

import { fromRisk } from "@/components/prediction-card";
import { takeHandoff } from "@/lib/handoff";
import { ResultTabs, type ResultTab } from "@/components/result-tabs";
import type { AgentEvent, RetrievedPassage } from "@/lib/types";
import { ChatPanel } from "./chat-panel";
import { ResidentPanel } from "./resident-panel";
import { useWorkbench } from "./state";

/** The prediction carried by the prediction tool's result event, if it has arrived. */
function earlyPrediction(events: AgentEvent[] | undefined) {
  for (const e of events ?? []) {
    if (e.type === "tool_result" && e.name === "predict_vaccination" && e.ok && e.risk_assessment) {
      return fromRisk(e.risk_assessment, e.barriers ?? []);
    }
  }
  return null;
}

export function Workbench() {
  const { state, dispatch, send, stop } = useWorkbench();
  const panel = useRef<HTMLElement>(null);

  const turn = state.turns.find((t) => t.id === state.selectedTurnId) ?? null;
  const result = turn?.result ?? null;
  const prediction = useMemo(() => {
    if (result?.risk_assessment) return fromRisk(result.risk_assessment, result.barriers ?? []);
    // While the run is going: the prediction tool's result carries the prediction.
    const early = earlyPrediction(turn?.events);
    if (early) return early;
    return state.scored;
  }, [result, turn?.events, state.scored]);
  const retrieved = useMemo(() => {
    const out: RetrievedPassage[] = [];
    for (const e of turn?.events ?? []) if (e.type === "tool_result" && e.passages) out.push(...e.passages);
    return out;
  }, [turn?.events]);

  // "Plan outreach" on the Prioritise page hands a resident over, with the score that page
  // computed: attach it once loaded and show the score (no new prediction is made).
  useEffect(() => {
    if (!state.hydrated) return;
    const handoff = takeHandoff();
    if (!handoff) return;
    dispatch({ type: "attach", resident: handoff.resident });
    if (handoff.prediction) dispatch({ type: "scored", view: handoff.prediction });
  }, [state.hydrated, dispatch]);

  // On narrow screens the panel is below the chat: bring it into view on a citation click.
  const highlightKey = state.highlight?.key;
  useEffect(() => {
    if (!highlightKey || !panel.current) return;
    if (window.matchMedia("(max-width: 1279px)").matches) panel.current.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [highlightKey]);

  return (
    <div className="grid grid-cols-1 gap-4 p-4 lg:grid-cols-[19rem_minmax(0,1fr)] xl:h-[calc(100dvh-6.5rem)] xl:grid-cols-[19rem_minmax(0,1fr)_27rem]">
      <section
        aria-label="Resident"
        className="flex max-h-[65dvh] flex-col rounded-lg border border-slate-200 bg-white shadow-sm lg:max-h-[calc(100dvh-7.5rem)] xl:max-h-none xl:min-h-0"
      >
        <ResidentPanel attached={state.attached} dispatch={dispatch} />
      </section>
      <section aria-label="Conversation" className="h-[70dvh] min-h-[28rem] rounded-lg border border-slate-200 bg-white shadow-sm lg:h-[calc(100dvh-7.5rem)] xl:h-auto xl:min-h-0">
        <ChatPanel state={state} dispatch={dispatch} send={send} stop={stop} />
      </section>
      <section
        ref={panel}
        aria-label="Result details"
        className="min-h-[24rem] rounded-lg border border-slate-200 bg-white shadow-sm lg:col-span-2 xl:col-span-1 xl:min-h-0"
      >
        <div className="border-b border-slate-100 px-4 pt-3 pb-1">
          <h2 className="text-sm font-semibold text-slate-800">3 · Prediction, evidence and actions</h2>
          <p className="text-xs text-slate-500">
            {turn ? "For the selected answer. Click an answer in the conversation to show its details." : "Details of the latest result."}
          </p>
        </div>
        <div className="h-[calc(100%-3.5rem)]">
          <ResultTabs
            result={result}
            prediction={prediction}
            tab={state.tab as ResultTab}
            onTab={(t) => dispatch({ type: "tab", tab: t })}
            highlight={state.highlight}
            scope={turn?.id ?? "none"}
            retrieved={turn?.status === "streaming" ? retrieved : undefined}
            running={turn?.status === "streaming"}
          />
        </div>
      </section>
    </div>
  );
}
