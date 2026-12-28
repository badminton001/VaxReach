"use client";

import {
  AlertTriangle,
  BookOpenText,
  Brain,
  CalendarPlus,
  CalendarX,
  CheckCircle2,
  CircleDot,
  FileText,
  Gauge,
  ListChecks,
  Loader2,
  PenLine,
  Save,
  Search,
  ShieldCheck,
  Wrench,
  XCircle,
} from "lucide-react";
import { useEffect, useState, type ComponentType } from "react";

import { INTENT_LABEL, NODE_LABEL, cn, seconds, toolCallLabel } from "@/lib/format";
import type { AgentEvent, RetrievedPassage, StepEvent, ToolCallEvent, ToolResultEvent } from "@/lib/types";

type Icon = ComponentType<{ className?: string; "aria-hidden"?: boolean }>;

const TOOL_ICON: Record<string, Icon> = {
  predict_vaccination: Gauge,
  search_guidance: Search,
  save_outreach_plan: Save,
  create_followup_task: CalendarPlus,
  create_pdf_brief: FileText,
  create_calendar_file: CalendarPlus,
  cancel_followup_task: CalendarX,
  supersede_outreach_plan: FileText,
};

const NODE_ICON: Record<string, Icon> = {
  understand: Brain,
  research: BookOpenText,
  ensure: ListChecks,
  compose: PenLine,
  validate: ShieldCheck,
  act: Wrench,
  finish: CheckCircle2,
};

export interface TraceItem {
  key: string;
  kind: "step" | "tool" | "error";
  t_ms: number;
  title: string;
  detail?: string;
  list?: string[];
  status: "done" | "running" | "failed" | "warning";
  ms?: number;
  passages?: RetrievedPassage[];
  icon: Icon;
  fallback?: boolean;
}

/** Turns the raw event stream (or a stored trace) into timeline rows: each tool call
 * is paired with its result, model-call records and answer tokens are left out. */
export function buildTrace(events: AgentEvent[]): TraceItem[] {
  const items: TraceItem[] = [];
  const tools = new Map<string, TraceItem>();
  for (const [i, e] of events.entries()) {
    if (e.type === "step") {
      items.push(stepItem(e, i));
    } else if (e.type === "tool_call") {
      const item = toolItem(e, i);
      tools.set(e.id, item);
      items.push(item);
    } else if (e.type === "tool_result") {
      const item = tools.get(e.id);
      if (item) applyResult(item, e);
    } else if (e.type === "error") {
      items.push({
        key: `e${i}`,
        kind: "error",
        t_ms: e.t_ms,
        title: e.fatal ? "Run stopped" : "Problem",
        detail: e.message,
        status: e.fatal ? "failed" : "warning",
        icon: AlertTriangle,
      });
    }
  }
  return items;
}

function stepItem(e: StepEvent, i: number): TraceItem {
  const base: TraceItem = {
    key: `s${i}`,
    kind: "step",
    t_ms: e.t_ms,
    title: e.label || NODE_LABEL[e.node] || e.node,
    status: "done",
    icon: NODE_ICON[e.node] ?? CircleDot,
    fallback: e.fallback,
  };
  if (e.node === "understand" && e.plan) {
    const intent = String(e.plan.intent ?? "");
    return { ...base, title: `Plan: ${INTENT_LABEL[intent] ?? intent}`, detail: e.label };
  }
  if (e.node === "compose") {
    return { ...base, title: e.label === "Rewriting the result" ? "Rewriting and re-checking citations" : "Writing the result and checking citations" };
  }
  if (e.node === "validate" && e.problems?.length) {
    return { ...base, status: "warning", title: e.label, list: e.problems };
  }
  if (e.node === "validate" && e.validation) {
    const removed = e.validation.sentences_removed?.length ?? 0;
    return {
      ...base,
      title: "Checked the result",
      detail: `${e.label}${removed ? `; ${removed} sentence(s) removed by the content rules` : ""}`,
    };
  }
  if (e.node === "finish") {
    return { ...base, title: e.status && e.status !== "completed" ? `Finished (${e.status})` : "Finished" };
  }
  if (e.fallback) return { ...base, status: "warning", title: `Fallback: ${e.label}` };
  return base;
}

function toolItem(e: ToolCallEvent, i: number): TraceItem {
  const query = e.name === "search_guidance" && typeof e.args.query === "string" ? `“${e.args.query}”` : undefined;
  return {
    key: `t${i}`,
    kind: "tool",
    t_ms: e.t_ms,
    title: toolCallLabel(e.name, e.args),
    detail: query,
    status: "running",
    icon: TOOL_ICON[e.name] ?? Wrench,
  };
}

function applyResult(item: TraceItem, e: ToolResultEvent) {
  item.status = e.ok ? "done" : "failed";
  item.ms = e.ms;
  const summary = e.ok ? e.summary : e.error || e.summary;
  item.detail = [item.detail, summary].filter(Boolean).join(" → ");
  item.passages = e.passages;
}

/** The label shown next to the timer while a run is in progress. */
export function currentActivity(items: TraceItem[]): string {
  const running = [...items].reverse().find((i) => i.status === "running");
  if (running) return running.title;
  const last = items.at(-1);
  if (!last) return "Starting…";
  if (last.icon === PenLine) return "Writing the result and checking citations…";
  if (last.title.startsWith("Plan:")) return "Choosing tools…";
  return last.title;
}

export function ElapsedTimer({ startedAt, stopped }: { startedAt: number; stopped?: number | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (stopped) return;
    const t = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(t);
  }, [stopped]);
  const ms = (stopped ?? now) - startedAt;
  return <span className="tabular-nums">{(Math.max(ms, 0) / 1000).toFixed(1)} s</span>;
}

const STATUS_ICON: Record<TraceItem["status"], { icon: Icon; className: string }> = {
  done: { icon: CheckCircle2, className: "text-emerald-600" },
  running: { icon: Loader2, className: "animate-spin text-brand-700" },
  failed: { icon: XCircle, className: "text-rose-600" },
  warning: { icon: AlertTriangle, className: "text-amber-600" },
};

export function TraceTimeline({
  items,
  live = false,
  onPassage,
}: {
  items: TraceItem[];
  live?: boolean;
  /** Retrieved passages are numbered for this run; the final result renumbers the
   * ones it cites, so passage chips are informational only. */
  onPassage?: (p: RetrievedPassage) => void;
}) {
  return (
    <ol className="relative space-y-2.5 border-l border-slate-200 pl-4" aria-live={live ? "polite" : undefined}>
      {items.map((item) => {
        const Status = STATUS_ICON[item.status];
        const Icon = item.icon;
        return (
          <li key={item.key} className="relative">
            <span className="absolute top-0.5 -left-[1.4rem] flex size-5 items-center justify-center rounded-full bg-white ring-1 ring-slate-200">
              <Icon className="size-3 text-slate-500" aria-hidden />
            </span>
            <div className="flex items-start gap-1.5">
              <Status.icon className={cn("mt-0.5 size-3.5 shrink-0", Status.className)} aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2 text-sm text-slate-800">
                  <span className={cn(item.fallback && "text-amber-800")}>{item.title}</span>
                  {item.fallback && (
                    <span className="rounded bg-amber-100 px-1 text-xs font-medium text-amber-900">fallback</span>
                  )}
                  <span className="text-xs text-slate-500 tabular-nums">
                    {seconds(item.t_ms)}
                    {typeof item.ms === "number" && ` · took ${seconds(item.ms)}`}
                  </span>
                </div>
                {item.detail && <p className="mt-0.5 text-xs break-words text-slate-500">{item.detail}</p>}
                {item.list && (
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-amber-900">
                    {item.list.map((p, i) => (
                      <li key={i}>{p}</li>
                    ))}
                  </ul>
                )}
                {item.passages && item.passages.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {item.passages.map((p) => (
                      <button
                        key={`${p.n}-${p.chunk_id}`}
                        type="button"
                        onClick={() => onPassage?.(p)}
                        title={`${p.chunk_id}${typeof p.score === "number" ? ` · score ${p.score.toFixed(2)}` : ""}`}
                        className="max-w-56 truncate rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-200"
                      >
                        {p.title}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
