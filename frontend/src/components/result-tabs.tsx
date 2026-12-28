"use client";

import { BookOpenText, Gauge, ShieldCheck, Wrench } from "lucide-react";

import type { AgentResult, RetrievedPassage } from "@/lib/types";
import { CitationList } from "./citations";
import { PredictionCard, type PredictionView } from "./prediction-card";
import { ActionsPanel, ChecksPanel } from "./result-view";
import { EmptyState, Tabs } from "./ui";

export type ResultTab = "prediction" | "evidence" | "actions" | "checks";

/** The right-hand panel: prediction, evidence, actions and checks of one run. */
export function ResultTabs({
  result,
  prediction,
  tab,
  onTab,
  highlight,
  scope,
  retrieved,
  running = false,
}: {
  result: AgentResult | null;
  prediction: PredictionView | null;
  tab: ResultTab;
  onTab: (t: ResultTab) => void;
  highlight?: { n: number; key: number } | null;
  scope: string;
  /** Passages retrieved so far while a run is in progress. */
  retrieved?: RetrievedPassage[];
  running?: boolean;
}) {
  const citations = result?.citations ?? [];
  const tabs = [
    { id: "prediction", label: <><Gauge className="size-4" aria-hidden /> Prediction</> },
    { id: "evidence", label: <><BookOpenText className="size-4" aria-hidden /> Evidence{citations.length ? ` (${citations.length})` : ""}</> },
    { id: "actions", label: <><Wrench className="size-4" aria-hidden /> Actions</> },
    { id: "checks", label: <><ShieldCheck className="size-4" aria-hidden /> Checks</> },
  ];
  return (
    <div className="flex h-full min-h-0 flex-col">
      <Tabs tabs={tabs} value={tab} onChange={(t) => onTab(t as ResultTab)} label="Result details" className="shrink-0 overflow-x-auto px-2" />
      <div className="min-h-0 flex-1 overflow-y-auto p-4" role="tabpanel">
        {tab === "prediction" &&
          (prediction ? (
            <PredictionCard view={prediction} />
          ) : (
            <EmptyState icon={<Gauge className="size-8" />} title="No prediction yet">
              {running
                ? "The prediction appears here when the agent has scored the resident."
                : "Pick a resident and score them on the left, or ask the agent about them."}
            </EmptyState>
          ))}
        {tab === "evidence" &&
          (citations.length > 0 ? (
            <>
              <p className="mb-3 text-xs text-slate-500">
                Passages from the knowledge base that the answer cites. Click a number in the answer to jump to its passage.
              </p>
              <CitationList citations={citations} highlight={highlight?.n} highlightKey={highlight?.key} scope={scope} />
            </>
          ) : retrieved && retrieved.length > 0 ? (
            <div>
              <p className="mb-2 text-xs text-slate-500">
                Retrieved so far ({retrieved.length} passages). The answer will cite the ones it uses, after the citation check.
              </p>
              <ul className="space-y-1 text-sm">
                {retrieved.map((p) => (
                  <li key={`${p.n}-${p.chunk_id}`} className="flex gap-2 text-slate-700">
                    <span className="font-mono text-xs text-slate-500">{p.n}</span> {p.title}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <EmptyState icon={<BookOpenText className="size-8" />} title="No evidence cited">
              {result ? "This answer cites no passage." : "Cited passages appear here with their source."}
            </EmptyState>
          ))}
        {tab === "actions" &&
          (result ? (
            <ActionsPanel result={result} />
          ) : (
            <EmptyState icon={<Wrench className="size-8" />} title="No actions yet">
              Saved plans, follow-up tasks and files appear here.
            </EmptyState>
          ))}
        {tab === "checks" &&
          (result ? (
            <ChecksPanel result={result} />
          ) : (
            <EmptyState icon={<ShieldCheck className="size-8" />} title="No checks yet">
              Citation checks, content rules, rewrites and fallbacks of the run appear here.
            </EmptyState>
          ))}
      </div>
    </div>
  );
}
