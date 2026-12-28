"use client";

import { ChevronRight, ClipboardList, Gauge, History, PlayCircle } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";

import { CitationList, CitedText } from "@/components/citations";
import { PredictionCard, fromPredict } from "@/components/prediction-card";
import { Badge, Card, EmptyState, ErrorNotice, PageHeader, Spinner, STATUS_TONE, TIER_TONE, Tabs } from "@/components/ui";
import { BARRIER_LABEL, INTENT_LABEL, TIER_LABEL, cn, formatDateTime, percent, seconds } from "@/lib/format";
import type { AgentRunSummary, OutreachPlan, PredictionRecord } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Tab = "runs" | "plans" | "predictions";

export function HistoryView() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = (params.get("tab") as Tab) || "runs";
  const setTab = (t: string) => router.replace(`/history?tab=${t}`, { scroll: false });
  return (
    <div className="mx-auto max-w-7xl p-4 sm:p-6">
      <PageHeader
        title="History"
        description="Every agent run with its full trace (open one to replay it), the outreach plans the agent saved and the predictions made."
      />
      <Tabs
        label="History sections"
        value={tab}
        onChange={setTab}
        className="mb-4"
        tabs={[
          { id: "runs", label: <><History className="size-4" aria-hidden /> Agent runs</> },
          { id: "plans", label: <><ClipboardList className="size-4" aria-hidden /> Outreach plans</> },
          { id: "predictions", label: <><Gauge className="size-4" aria-hidden /> Predictions</> },
        ]}
      />
      {tab === "runs" && <RunsTable />}
      {tab === "plans" && <Plans selected={params.get("plan")} />}
      {tab === "predictions" && <Predictions />}
    </div>
  );
}

/** The scenario evaluation stores its runs under session IDs starting with eval_. */
function useHideEvaluation() {
  const [hide, setHide] = useState(true);
  const toggle = (
    <label className="flex items-center gap-1.5 text-xs text-slate-600">
      <input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} className="accent-brand-700" />
      Hide scenario-evaluation runs
    </label>
  );
  return { hide, toggle };
}

function RunsTable() {
  const { data, error, loading, reload } = useApi<AgentRunSummary[]>("/api/v1/agent/runs?limit=500");
  const { hide, toggle } = useHideEvaluation();
  const rows = useMemo(() => (data ?? []).filter((r) => !hide || !r.session_id.startsWith("eval_")), [data, hide]);
  return (
    <Card title={`Agent runs${data ? ` (${rows.length})` : ""}`} actions={toggle} bodyClassName="p-0">
      {error ? (
        <div className="p-4"><ErrorNotice error={error} onRetry={reload} /></div>
      ) : loading && !data ? (
        <div className="p-4"><Spinner /></div>
      ) : rows.length === 0 ? (
        <EmptyState icon={<History className="size-8" />} title="No runs yet">
          Ask the agent something on the Workbench; every run is stored with its trace.
        </EmptyState>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">When</th>
                <th scope="col" className="px-4 py-2 font-medium">Request</th>
                <th scope="col" className="px-4 py-2 font-medium">Status</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">Duration</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">Model / tool calls</th>
                <th scope="col" className="px-4 py-2 font-medium">Conversation</th>
                <th scope="col" className="px-4 py-2"><span className="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50">
                  <td className="px-4 py-2 whitespace-nowrap text-slate-600">{formatDateTime(r.created_at)}</td>
                  <td className="px-4 py-2 text-slate-800">{INTENT_LABEL[r.intent] ?? r.intent}</td>
                  <td className="px-4 py-2"><Badge tone={STATUS_TONE[r.status] ?? "slate"}>{r.status}</Badge></td>
                  <td className="px-4 py-2 text-right text-slate-600 tabular-nums">{seconds(r.duration_ms)}</td>
                  <td className="px-4 py-2 text-right text-slate-600 tabular-nums">{r.llm_calls} / {r.tool_calls}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-500">{r.session_id.slice(0, 22)}</td>
                  <td className="px-4 py-2 text-right">
                    <Link href={`/history/runs/${r.id}`} className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline">
                      <PlayCircle className="size-4" aria-hidden /> Replay
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Plans({ selected }: { selected: string | null }) {
  const router = useRouter();
  const { data, error, loading, reload } = useApi<OutreachPlan[]>("/api/v1/outreach-plans?limit=500");
  const { hide, toggle } = useHideEvaluation();
  const plans = useMemo(() => (data ?? []).filter((p) => !hide || !p.session_id.startsWith("eval_") || p.id === selected), [data, hide, selected]);
  const select = (id: string) => router.replace(`/history?tab=plans&plan=${id}`, { scroll: false });
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]">
      <Card title={`Outreach plans${data ? ` (${plans.length})` : ""}`} actions={toggle} bodyClassName="p-0">
        {error ? (
          <div className="p-4"><ErrorNotice error={error} onRetry={reload} /></div>
        ) : loading && !data ? (
          <div className="p-4"><Spinner /></div>
        ) : plans.length === 0 ? (
          <EmptyState icon={<ClipboardList className="size-8" />} title="No plans yet">
            Ask the agent to prepare an outreach plan for a resident; it saves the plan here.
          </EmptyState>
        ) : (
          <ul className="max-h-[70dvh] divide-y divide-slate-100 overflow-y-auto">
            {plans.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  onClick={() => select(p.id)}
                  aria-current={p.id === selected ? "true" : undefined}
                  className={cn("flex w-full items-start gap-2 px-4 py-2.5 text-left hover:bg-slate-50", p.id === selected && "bg-brand-50")}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-xs font-semibold text-slate-700">{p.profile_id ?? "questionnaire"}</span>
                      {p.risk_tier && <Badge tone={TIER_TONE[p.risk_tier] ?? "slate"}>{TIER_LABEL[p.risk_tier] ?? p.risk_tier}</Badge>}
                      {p.status === "superseded" && <Badge tone="amber">Superseded</Badge>}
                      <span className="text-xs text-slate-500 tabular-nums">{percent(p.probability)}</span>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-xs text-slate-600">{p.summary}</p>
                    <p className="mt-0.5 text-xs text-slate-500">{formatDateTime(p.created_at)} · {p.contact_channel}</p>
                  </div>
                  <ChevronRight className="mt-1 size-4 shrink-0 text-slate-300" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {selected ? <PlanDetail id={selected} /> : (
        <Card><EmptyState icon={<ClipboardList className="size-8" />} title="Select a plan">The plan&apos;s talking points, actions and evidence appear here.</EmptyState></Card>
      )}
    </div>
  );
}

function PlanDetail({ id }: { id: string }) {
  const { data: plan, error, loading, reload } = useApi<OutreachPlan>(`/api/v1/outreach-plans/${encodeURIComponent(id)}`);
  const [highlight, setHighlight] = useState<{ n: number; key: number } | null>(null);
  if (error) return <ErrorNotice error={error} onRetry={reload} />;
  if (loading || !plan) return <Card><Spinner /></Card>;
  const cite = (n: number) => setHighlight({ n, key: Date.now() });
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
      <Card
        title={<span className="flex items-center gap-2">Plan for {plan.profile_id ?? "a questionnaire"} <span className="font-mono text-xs font-normal text-slate-500">{plan.id}</span></span>}
        actions={<Link href={`/history/runs/${plan.run_id}`} className="text-xs font-medium text-brand-700 hover:underline">Replay the run</Link>}
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            {plan.risk_tier && <Badge tone={TIER_TONE[plan.risk_tier] ?? "slate"}>{TIER_LABEL[plan.risk_tier]}</Badge>}
            <span>Probability {percent(plan.probability)}</span>
            <span>· contact by {plan.contact_channel}</span>
            <span>· {formatDateTime(plan.created_at)}</span>
            <Badge tone={STATUS_TONE[plan.status] ?? "slate"}>{plan.status === "superseded" ? "Superseded" : plan.status}</Badge>
          </div>
          {plan.status === "superseded" && (
            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              This plan was superseded by a later correction in the same conversation.
              {plan.replaced_by && (
                <>
                  {" "}
                  <Link href={`/history?tab=plans&plan=${plan.replaced_by}`} className="font-medium underline underline-offset-2">
                    Open newer plan ({plan.replaced_by})
                  </Link>
                </>
              )}
            </div>
          )}
          {plan.barriers && plan.barriers.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {plan.barriers.map((b) => <Badge key={b} tone="brand">{BARRIER_LABEL[b] ?? b}</Badge>)}
            </div>
          )}
          <p className="text-sm font-medium text-slate-800">{plan.summary}</p>
          <p className="text-sm leading-6 text-slate-700"><CitedText text={plan.answer} citations={plan.citations} onCite={cite} /></p>
          {plan.talking_points.length > 0 && (
            <div>
              <h3 className="text-xs font-semibold text-slate-600">Talking points</h3>
              <ul className="mt-2 space-y-2">
                {plan.talking_points.map((p, i) => (
                  <li key={i} className="rounded-md border border-slate-200 bg-slate-50/60 p-3 text-sm leading-6">
                    {p.barrier_code && <Badge tone="brand" className="mb-1">{BARRIER_LABEL[p.barrier_code] ?? p.barrier_code}</Badge>}
                    <p><CitedText text={p.text} citations={plan.citations} onCite={cite} /></p>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {plan.recommended_actions.length > 0 && (
            <div>
              <h3 className="text-xs font-semibold text-slate-600">Recommended actions</h3>
              <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm leading-6">
                {plan.recommended_actions.map((a, i) => <li key={i}><CitedText text={a} citations={plan.citations} onCite={cite} /></li>)}
              </ol>
            </div>
          )}
        </div>
      </Card>
      <Card title={`Evidence (${plan.citations.length})`} bodyClassName="max-h-[75dvh] overflow-y-auto">
        <CitationList citations={plan.citations} highlight={highlight?.n} highlightKey={highlight?.key} scope={plan.id} />
      </Card>
    </div>
  );
}

function Predictions() {
  const { data, error, loading, reload } = useApi<PredictionRecord[]>("/api/v1/predictions?limit=500");
  const [selected, setSelected] = useState<string | null>(null);
  const record = data?.find((r) => r.id === selected) ?? null;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_26rem]">
      <Card title={`Predictions${data ? ` (${data.length})` : ""}`} bodyClassName="p-0">
        {error ? (
          <div className="p-4"><ErrorNotice error={error} onRetry={reload} /></div>
        ) : loading && !data ? (
          <div className="p-4"><Spinner /></div>
        ) : !data?.length ? (
          <EmptyState icon={<Gauge className="size-8" />} title="No predictions yet">Score a resident on the Workbench.</EmptyState>
        ) : (
          <div className="max-h-[70dvh] overflow-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-slate-50 text-left text-xs text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">When</th>
                  <th scope="col" className="px-4 py-2 font-medium">Resident</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">Probability</th>
                  <th scope="col" className="px-4 py-2 font-medium">Priority</th>
                  <th scope="col" className="px-4 py-2 font-medium">Main barrier</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.map((r) => (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    onClick={() => setSelected(r.id)}
                    onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setSelected(r.id)}
                    aria-selected={r.id === selected}
                    className={cn("cursor-pointer hover:bg-slate-50", r.id === selected && "bg-brand-50")}
                  >
                    <td className="px-4 py-2 whitespace-nowrap text-slate-600">{formatDateTime(r.created_at)}</td>
                    <td className="px-4 py-2 font-mono text-xs text-slate-700">{r.profile_id ?? "questionnaire"}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{percent(r.result.probability)}</td>
                    <td className="px-4 py-2"><Badge tone={TIER_TONE[r.result.risk_tier] ?? "slate"}>{TIER_LABEL[r.result.risk_tier]}</Badge></td>
                    <td className="px-4 py-2 text-slate-700">{BARRIER_LABEL[r.result.barriers[0]] ?? r.result.barriers[0]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Card title="Prediction details">
        {record ? <PredictionCard view={fromPredict(record.result, record.profile_id)} /> : (
          <EmptyState icon={<Gauge className="size-8" />} title="Select a prediction" />
        )}
      </Card>
    </div>
  );
}
