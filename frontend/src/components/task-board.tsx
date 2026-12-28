"use client";

import { CalendarClock, CheckCircle2, ClipboardList, PlayCircle, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { Badge, Button, Disclosure, EmptyState, ErrorNotice, PageHeader, Spinner, TIER_TONE } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { TIER_LABEL, cn, formatDate, formatDateTime, todayIso } from "@/lib/format";
import type { AgentRunSummary, FollowupTask } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const COLUMNS = [
  { id: "overdue", title: "Overdue", tone: "border-rose-300 bg-rose-50/40" },
  { id: "today", title: "Due today", tone: "border-amber-300 bg-amber-50/40" },
  { id: "week", title: "Next 7 days", tone: "border-brand-200 bg-brand-50/30" },
  { id: "later", title: "Later", tone: "border-slate-200 bg-slate-50" },
] as const;

type TaskStatus = "open" | "done" | "cancelled";
const STATUS_LABEL: Record<string, string> = { open: "Open", done: "Done", cancelled: "Cancelled" };

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function column(due: string, today: string): (typeof COLUMNS)[number]["id"] {
  if (due < today) return "overdue";
  if (due === today) return "today";
  if (due <= addDays(today, 7)) return "week";
  return "later";
}

function TaskLinks({ task }: { task: FollowupTask }) {
  return (
    <>
      <span className="font-mono text-slate-500">{task.profile_id ?? "questionnaire"}</span>
      {task.plan_id && (
        <Link href={`/history?tab=plans&plan=${task.plan_id}`} className="inline-flex items-center gap-1 font-medium text-brand-700 hover:underline">
          <ClipboardList className="size-3.5" aria-hidden /> Plan
        </Link>
      )}
      <Link href={`/history/runs/${task.run_id}`} className="inline-flex items-center gap-1 font-medium text-brand-700 hover:underline">
        <PlayCircle className="size-3.5" aria-hidden /> Run
      </Link>
    </>
  );
}

/** Follow-up tasks created by the agent: open ones by due date, closed ones below.
 * Outreach workers mark a task done or cancelled here (PATCH /api/v1/followup-tasks/{id}). */
export function TaskBoard() {
  const { data, error, loading, reload } = useApi<FollowupTask[]>("/api/v1/followup-tasks?limit=500");
  // The scenario evaluation runs under session IDs starting with eval_; a task
  // carries only its run ID, so the runs tell which tasks came from the evaluation.
  const { data: runs } = useApi<AgentRunSummary[]>("/api/v1/agent/runs?limit=500");
  const evalRuns = useMemo(() => new Set((runs ?? []).filter((r) => r.session_id.startsWith("eval_")).map((r) => r.id)), [runs]);
  const [owner, setOwner] = useState("");
  const [hideEval, setHideEval] = useState(true);
  const [focus, setFocus] = useState<string | null>(null);
  // Tasks changed on this page, by ID (newer than `data` until the next reload).
  const [changed, setChanged] = useState<Record<string, FollowupTask>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [announce, setAnnounce] = useState("");
  // "Today" is the viewer's date, read in the browser (not while prerendering).
  const [today, setToday] = useState<string | null>(null);

  useEffect(() => {
    // A link such as /tasks#task_123 highlights that task.
    const id = window.location.hash.slice(1);
    const t = setTimeout(() => {
      setToday(todayIso());
      if (id) setFocus(id);
    }, 0);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    if (focus && data) document.getElementById(focus)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focus, data]);

  const all = useMemo(() => (data ?? []).map((t) => changed[t.id] ?? t), [data, changed]);
  const owners = useMemo(() => [...new Set(all.map((t) => t.owner))].sort(), [all]);
  const visible = useMemo(
    () =>
      all
        .filter((t) => !owner || t.owner === owner)
        .filter((t) => !hideEval || t.id === focus || !evalRuns.has(t.run_id)),
    [all, owner, hideEval, focus, evalRuns],
  );
  const open = useMemo(() => visible.filter((t) => t.status === "open").sort((a, b) => a.due_date.localeCompare(b.due_date)), [visible]);
  const closed = useMemo(
    () => visible.filter((t) => t.status !== "open").sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? "")),
    [visible],
  );

  const setStatus = async (task: FollowupTask, status: TaskStatus) => {
    setBusy(task.id);
    setActionError(null);
    try {
      const updated = await api.patch<FollowupTask>(`/api/v1/followup-tasks/${encodeURIComponent(task.id)}`, { status });
      setChanged((c) => ({ ...c, [updated.id]: updated }));
      setAnnounce(`Task for ${updated.owner} due ${formatDate(updated.due_date)}: ${STATUS_LABEL[updated.status] ?? updated.status}.`);
    } catch (e) {
      setActionError(toApiError(e));
    } finally {
      setBusy(null);
    }
  };

  const refresh = () => {
    setChanged({});
    reload();
  };

  return (
    <div className="mx-auto max-w-7xl p-4 sm:p-6">
      <PageHeader
        title="Follow-up board"
        description="Follow-up tasks the agent created. Open tasks are grouped by due date; mark a task done once the follow-up has happened, or cancel it. Each card links to its outreach plan and to the run that created it."
        actions={
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-sm text-slate-600">
              Owner
              <select value={owner} onChange={(e) => setOwner(e.target.value)} className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm">
                <option value="">Everyone</option>
                {owners.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1.5 text-xs text-slate-600">
              <input type="checkbox" checked={hideEval} onChange={(e) => setHideEval(e.target.checked)} className="accent-brand-700" />
              Hide scenario-evaluation tasks
            </label>
            <Button size="sm" onClick={refresh}><RefreshCw className="size-3.5" aria-hidden /> Refresh</Button>
          </div>
        }
      />
      <p className="sr-only" aria-live="polite">{announce}</p>
      {actionError && (
        <div className="mb-4">
          <ErrorNotice error={actionError} />
        </div>
      )}
      {error ? (
        <ErrorNotice error={error} onRetry={refresh} />
      ) : (loading && !data) || today === null ? (
        <Spinner />
      ) : (
        <>
          {open.length === 0 ? (
            <EmptyState icon={<CalendarClock className="size-8" />} title="No open follow-ups">
              Ask the agent for an outreach plan with a follow-up; the task appears here.
            </EmptyState>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
              {COLUMNS.map((col) => {
                const items = open.filter((t) => column(t.due_date, today) === col.id);
                return (
                  <section key={col.id} aria-label={col.title} className={cn("rounded-lg border p-3", col.tone)}>
                    <h2 className="mb-2 flex items-center justify-between text-sm font-semibold text-slate-800">
                      {col.title} <span className="rounded-full bg-white px-2 text-xs font-medium text-slate-600 ring-1 ring-slate-200">{items.length}</span>
                    </h2>
                    <ul className="space-y-2">
                      {items.map((t) => (
                        <li
                          key={t.id}
                          id={t.id}
                          className={cn("rounded-md border bg-white p-3 shadow-sm", t.id === focus ? "border-amber-400 ring-2 ring-amber-200" : "border-slate-200")}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="text-sm font-medium text-slate-900">{t.owner}</div>
                              <div className="text-xs text-slate-500">{formatDate(t.due_date)}</div>
                            </div>
                            {t.risk_tier && <Badge tone={TIER_TONE[t.risk_tier] ?? "slate"}>{TIER_LABEL[t.risk_tier] ?? t.risk_tier}</Badge>}
                          </div>
                          <p className="mt-2 line-clamp-4 text-sm text-slate-700" title={t.description}>{t.description}</p>
                          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                            <TaskLinks task={t} />
                          </div>
                          <div className="mt-2.5 flex flex-wrap gap-2 border-t border-slate-100 pt-2.5">
                            <Button
                              size="sm"
                              variant="primary"
                              loading={busy === t.id}
                              disabled={busy !== null}
                              onClick={() => void setStatus(t, "done")}
                              aria-label={`Mark the follow-up for ${t.owner} due ${formatDate(t.due_date)} done`}
                            >
                              <CheckCircle2 className="size-3.5" aria-hidden /> Done
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy !== null}
                              onClick={() => void setStatus(t, "cancelled")}
                              aria-label={`Cancel the follow-up for ${t.owner} due ${formatDate(t.due_date)}`}
                            >
                              <XCircle className="size-3.5" aria-hidden /> Cancel
                            </Button>
                          </div>
                        </li>
                      ))}
                      {items.length === 0 && <li className="py-4 text-center text-xs text-slate-500">No tasks</li>}
                    </ul>
                  </section>
                );
              })}
            </div>
          )}
          <section aria-label="Closed tasks" className="mt-6 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <Disclosure summary={<>Closed tasks <span className="font-normal text-slate-500">({closed.length})</span></>} defaultOpen={closed.length > 0 && closed.length <= 5}>
              {closed.length === 0 ? (
                <p className="text-sm text-slate-500">Tasks marked done or cancelled are listed here.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {closed.map((t) => {
                    const last = t.status_history?.at(-1);
                    return (
                      <li key={t.id} id={t.id} className="flex flex-wrap items-start justify-between gap-3 py-2.5">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2 text-sm">
                            <Badge tone={t.status === "done" ? "emerald" : "slate"}>{STATUS_LABEL[t.status] ?? t.status}</Badge>
                            <span className="font-medium text-slate-900">{t.owner}</span>
                            <span className="text-xs text-slate-500">due {formatDate(t.due_date)}</span>
                            {t.updated_at && <span className="text-xs text-slate-500">· {STATUS_LABEL[t.status]?.toLowerCase()} {formatDateTime(t.updated_at)}</span>}
                          </div>
                          <p className="mt-1 line-clamp-2 text-sm text-slate-600" title={t.description}>{t.description}</p>
                          {last?.note && <p className="mt-0.5 text-xs text-slate-500">Note: {last.note}</p>}
                          <div className="mt-1 flex flex-wrap items-center gap-3 text-xs">
                            <TaskLinks task={t} />
                          </div>
                        </div>
                        <Button
                          size="sm"
                          loading={busy === t.id}
                          disabled={busy !== null}
                          onClick={() => void setStatus(t, "open")}
                          aria-label={`Reopen the follow-up for ${t.owner} due ${formatDate(t.due_date)}`}
                        >
                          <RotateCcw className="size-3.5" aria-hidden /> Reopen
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Disclosure>
          </section>
        </>
      )}
      <p className="mt-4 text-xs text-slate-500">
        A status change is saved in the database with its time and kept in the task&apos;s history. The calendar (.ics) file of each task is
        linked from its run.
      </p>
    </div>
  );
}
