"use client";

import {
  AlertTriangle,
  Ban,
  Bot,
  CalendarClock,
  CheckCircle2,
  Download,
  FileText,
  LifeBuoy,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import Link from "next/link";

import { ACTION_LABEL, BARRIER_LABEL, INTENT_LABEL, bytes, cn, formatDate, seconds } from "@/lib/format";
import type { AgentAction, AgentResult } from "@/lib/types";
import { CitedText } from "./citations";
import { Badge, STATUS_TONE } from "./ui";

/** The written part of a result: answer, talking points, recommended actions. */
export function ResultBody({ result, onCite }: { result: AgentResult; onCite?: (n: number) => void }) {
  const citations = result.citations ?? [];
  const points = result.talking_points ?? [];
  const actions = result.recommended_actions ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={STATUS_TONE[result.status] ?? "slate"}>{result.status}</Badge>
        <Badge tone="slate">{INTENT_LABEL[result.intent] ?? result.intent}</Badge>
        {result.abstained && <Badge tone="amber">No supporting passage found</Badge>}
        {(result.fallbacks?.length ?? 0) > 0 && (
          <Badge tone="amber" title={result.fallbacks?.join("; ")}>
            <LifeBuoy className="size-3" aria-hidden /> {result.fallbacks?.length} fallback step(s)
          </Badge>
        )}
        <span className="text-xs text-slate-500 tabular-nums">{seconds(result.stats.duration_ms)}</span>
      </div>

      <p className="text-sm leading-6 text-slate-800">
        <CitedText text={result.answer} citations={citations} onCite={onCite} />
      </p>

      {points.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Talking points</h3>
          <ul className="mt-2 space-y-2">
            {points.map((p, i) => (
              <li key={i} className="rounded-md border border-slate-200 bg-slate-50/60 p-3">
                {p.barrier_code && (
                  <Badge tone="brand" className="mb-1.5">
                    {BARRIER_LABEL[p.barrier_code] ?? p.barrier_code}
                  </Badge>
                )}
                <p className="text-sm leading-6 text-slate-800">
                  <CitedText text={p.text} citations={citations} onCite={onCite} />
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {actions.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Recommended actions</h3>
          <ol className="mt-2 list-decimal space-y-1.5 pl-5 text-sm leading-6 text-slate-800 marker:text-slate-500">
            {actions.map((a, i) => (
              <li key={i}>
                <CitedText text={a} citations={citations} onCite={onCite} />
              </li>
            ))}
          </ol>
        </div>
      )}

      <ActionChips result={result} />
      <p className="text-xs text-slate-500 italic">{result.disclaimer}</p>
    </div>
  );
}

/** A one-line summary of what was saved, with the downloads. */
export function ActionChips({ result }: { result: AgentResult }) {
  const records = result.records;
  const files = records.files ?? [];
  if (!records.outreach_plan_id && !records.followup_task_id && files.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs text-emerald-900">
      <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
      {records.outreach_plan_id && (
        <Link href={`/history?tab=plans&plan=${records.outreach_plan_id}`} className="font-medium underline-offset-2 hover:underline">
          Plan saved
        </Link>
      )}
      {records.followup_task && (
        <Link href={`/tasks#${records.followup_task_id}`} className="font-medium underline-offset-2 hover:underline">
          Follow-up: {records.followup_task.owner}, {formatDate(records.followup_task.due_date)}
        </Link>
      )}
      {files.map((f) => (
        <a
          key={f.file_id}
          href={f.url}
          download={f.filename}
          className="inline-flex items-center gap-1 rounded bg-white px-1.5 py-0.5 font-medium text-emerald-900 ring-1 ring-emerald-200 hover:bg-emerald-100"
        >
          <Download className="size-3" aria-hidden />
          {f.kind === "pdf_brief" ? "PDF brief" : f.kind === "calendar" ? "Calendar (.ics)" : f.filename}
        </a>
      ))}
    </div>
  );
}

function actionState(a: AgentAction) {
  if (a.ok) return { icon: CheckCircle2, className: "text-emerald-600", text: "done" };
  if (a.skipped) return { icon: Ban, className: "text-slate-500", text: "skipped" };
  return { icon: XCircle, className: "text-rose-600", text: "failed" };
}

export function ActionsPanel({ result }: { result: AgentResult }) {
  const actions = result.actions ?? [];
  const records = result.records;
  const files = records.files ?? [];
  return (
    <div className="space-y-4">
      {actions.length === 0 ? (
        <p className="text-sm text-slate-500">This request did not call for any action.</p>
      ) : (
        <ul className="space-y-2" aria-label="Actions">
          {actions.map((a) => {
            const s = actionState(a);
            return (
              <li key={a.type} className="rounded-md border border-slate-200 p-2.5">
                <div className="flex items-center gap-2 text-sm">
                  <s.icon className={cn("size-4 shrink-0", s.className)} aria-hidden />
                  <span className="font-medium text-slate-800">{ACTION_LABEL[a.type] ?? a.type}</span>
                  <span className="text-xs text-slate-500">{s.text}</span>
                  {a.by && (
                    <Badge tone={a.by === "fallback" ? "amber" : "slate"} className="ml-auto" title="Who called the tool">
                      {a.by === "fallback" ? <LifeBuoy className="size-3" aria-hidden /> : <Bot className="size-3" aria-hidden />}
                      {a.by === "fallback" ? "fallback" : a.by === "code" ? "rule" : "model"}
                    </Badge>
                  )}
                </div>
                {(a.reason || a.error) && <p className="mt-1 pl-6 text-xs text-slate-600">{a.error ?? a.reason}</p>}
                {a.id && <p className="mt-0.5 pl-6 font-mono text-xs text-slate-500">{a.id}</p>}
                {a.replaced_by && (
                  <p className="mt-0.5 pl-6 text-xs text-slate-600">
                    Replaced by <span className="font-mono">{a.replaced_by}</span>
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {records.followup_task && (
        <div className="rounded-md border border-slate-200 p-3">
          <div className="flex items-center gap-1.5 text-sm font-medium text-slate-800">
            <CalendarClock className="size-4 text-slate-500" aria-hidden /> Follow-up task
          </div>
          <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
            <dt className="text-slate-500">Owner</dt>
            <dd className="text-slate-800">{records.followup_task.owner}</dd>
            <dt className="text-slate-500">Due</dt>
            <dd className="text-slate-800">{formatDate(records.followup_task.due_date)}</dd>
            <dt className="text-slate-500">Status</dt>
            <dd className="text-slate-800">{records.followup_task.status}</dd>
          </dl>
          <p className="mt-1.5 text-sm text-slate-700">{records.followup_task.description}</p>
          <Link href={`/tasks#${records.followup_task_id}`} className="mt-1.5 inline-block text-xs font-medium text-brand-700 hover:underline">
            Open the follow-up board
          </Link>
        </div>
      )}

      {records.outreach_plan_id && (
        <p className="text-sm">
          <Link href={`/history?tab=plans&plan=${records.outreach_plan_id}`} className="font-medium text-brand-700 hover:underline">
            Open the saved outreach plan
          </Link>{" "}
          <span className="font-mono text-xs text-slate-500">{records.outreach_plan_id}</span>
        </p>
      )}

      {files.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Files</h3>
          <ul className="mt-1.5 space-y-1.5">
            {files.map((f) => (
              <li key={f.file_id}>
                <a
                  href={f.url}
                  download={f.filename}
                  className="inline-flex items-center gap-2 rounded-md border border-slate-200 px-2.5 py-1.5 text-sm text-slate-800 hover:border-brand-200 hover:bg-brand-50"
                >
                  {f.kind === "pdf_brief" ? <FileText className="size-4 text-rose-600" aria-hidden /> : <CalendarClock className="size-4 text-sky-600" aria-hidden />}
                  {f.filename}
                  <span className="text-xs text-slate-500">{bytes(f.size)}</span>
                  <Download className="size-3.5 text-slate-500" aria-hidden />
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {records.prediction_id && (
        <p className="text-xs text-slate-500">
          Prediction stored as <span className="font-mono">{records.prediction_id}</span>
        </p>
      )}
    </div>
  );
}

/** The reliability measures of the run, shown rather than hidden. */
export function ChecksPanel({ result }: { result: AgentResult }) {
  const v = result.validation;
  const removed = (v?.sentences_removed ?? []) as { rule?: string; sentence?: string }[];
  const firstDraft = v?.problems_in_first_draft ?? [];
  const rewritten = (v?.attempts ?? 1) > 1;
  return (
    <div className="space-y-4 text-sm">
      <div className="grid grid-cols-2 gap-2">
        <Check ok={(v?.invalid_citations_removed?.length ?? 0) === 0} label="Citation numbers">
          {(v?.invalid_citations_removed?.length ?? 0) === 0
            ? `all valid (${v?.cited_passages ?? result.citations?.length ?? 0} passages cited)`
            : `removed invalid ${v?.invalid_citations_removed?.map((n) => `[${n}]`).join(" ")}`}
        </Check>
        <Check ok={(v?.ungrounded_points ?? 0) === 0} label="Talking points">
          {(v?.ungrounded_points ?? 0) === 0 ? "each cites a passage" : `${v?.ungrounded_points} without a source removed`}
        </Check>
        <Check ok={removed.length === 0} label="Content rules">
          {removed.length === 0 ? "no sentence removed" : `${removed.length} sentence(s) removed`}
        </Check>
        <Check ok={!rewritten} label="Rewrites" neutral>
          {rewritten ? `rewritten once (${firstDraft.length} problem(s) in the first draft)` : "first draft passed"}
        </Check>
      </div>

      {firstDraft.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Problems found in the first draft</h3>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-slate-700">
            {firstDraft.map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      {removed.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Sentences removed</h3>
          <ul className="mt-1 space-y-1.5">
            {removed.map((s, i) => (
              <li key={i} className="rounded bg-rose-50 px-2 py-1.5 text-xs text-rose-900">
                <span className="font-mono">{s.rule}</span>: <span className="line-through decoration-rose-400">{s.sentence}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {(v?.talking_points_dropped ?? 0) > 0 && (
        <p className="text-xs text-slate-600">{v?.talking_points_dropped} extra talking point(s) dropped (limit for this kind of request).</p>
      )}

      <div>
        <h3 className="text-xs font-semibold text-slate-600">Fallbacks</h3>
        {(result.fallbacks?.length ?? 0) === 0 ? (
          <p className="mt-1 text-xs text-slate-600">None: the model chose every tool itself.</p>
        ) : (
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-amber-900">
            {result.fallbacks?.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        )}
      </div>

      {((result.errors?.length ?? 0) > 0 || (result.warnings?.length ?? 0) > 0) && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Errors and warnings</h3>
          <ul className="mt-1 space-y-1 text-xs">
            {result.errors?.map((e, i) => (
              <li key={`e${i}`} className="flex gap-1.5 text-rose-800">
                <XCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                <span>
                  <code className="font-mono">{e.code}</code>: {e.message}
                </span>
              </li>
            ))}
            {result.warnings?.map((w, i) => (
              <li key={`w${i}`} className="flex gap-1.5 text-amber-900">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                {w}
              </li>
            ))}
          </ul>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 rounded-md bg-slate-50 p-3 text-xs">
        <dt className="text-slate-500">Duration</dt>
        <dd className="text-slate-800 tabular-nums">{seconds(result.stats.duration_ms)}</dd>
        <dt className="text-slate-500">Model calls</dt>
        <dd className="text-slate-800 tabular-nums">{result.stats.llm_calls}</dd>
        <dt className="text-slate-500">Tool calls</dt>
        <dd className="text-slate-800 tabular-nums">{result.stats.tool_calls}</dd>
        <dt className="text-slate-500">Passages retrieved</dt>
        <dd className="text-slate-800 tabular-nums">{result.stats.passages_retrieved}</dd>
        <dt className="text-slate-500">Run ID</dt>
        <dd className="font-mono break-all text-slate-800">
          <Link href={`/history/runs/${result.run_id}`} className="hover:underline">
            {result.run_id}
          </Link>
        </dd>
      </dl>
    </div>
  );
}

function Check({
  ok,
  label,
  children,
  neutral = false,
}: {
  ok: boolean;
  label: string;
  children: React.ReactNode;
  neutral?: boolean;
}) {
  return (
    <div className={cn("rounded-md border p-2", ok ? "border-emerald-200 bg-emerald-50/50" : neutral ? "border-sky-200 bg-sky-50/50" : "border-amber-200 bg-amber-50/50")}>
      <div className="flex items-center gap-1 text-xs font-medium text-slate-700">
        {ok ? (
          <ShieldCheck className="size-3.5 text-emerald-600" aria-hidden />
        ) : (
          <AlertTriangle className={cn("size-3.5", neutral ? "text-sky-600" : "text-amber-600")} aria-hidden />
        )}
        {label}
      </div>
      <div className="mt-0.5 text-xs text-slate-600">{children}</div>
    </div>
  );
}
