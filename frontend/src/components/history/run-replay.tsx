"use client";

import { ArrowLeft, FastForward, Pause, Play, RotateCcw, Video } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { fromRisk } from "@/components/prediction-card";
import { ResultTabs, type ResultTab } from "@/components/result-tabs";
import { ResultBody } from "@/components/result-view";
import { TraceTimeline, buildTrace } from "@/components/trace";
import { Badge, Button, Card, ErrorNotice, Notice, Spinner, STATUS_TONE } from "@/components/ui";
import { INTENT_LABEL, formatDateTime, seconds } from "@/lib/format";
import type { StoredRun } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const SPEEDS = [1, 2, 4];

/** Plays a stored run back in time order: the trace as it happened, then the result.
 * Clearly marked as a recording. */
export function RunReplay() {
  const { id } = useParams<{ id: string }>();
  const { data: run, error, loading, reload } = useApi<StoredRun>(`/api/v1/agent/runs/${encodeURIComponent(id)}`);
  if (error) return <div className="mx-auto max-w-4xl p-6"><ErrorNotice error={error} title="Could not load this run" onRetry={reload} /></div>;
  if (loading || !run) return <div className="p-6"><Spinner label="Loading the run…" /></div>;
  return <Player run={run} />;
}

function Player({ run }: { run: StoredRun }) {
  const duration = Math.max(run.duration_ms, ...run.trace.map((e) => e.t_ms), 1);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const [tab, setTab] = useState<ResultTab>("prediction");
  const [highlight, setHighlight] = useState<{ n: number; key: number } | null>(null);

  useEffect(() => {
    if (!playing) return;
    const step = 100;
    const timer = setInterval(() => {
      setT((x) => {
        const next = x + step * speed;
        if (next >= duration) {
          setPlaying(false);
          return duration;
        }
        return next;
      });
    }, step);
    return () => clearInterval(timer);
  }, [playing, speed, duration]);

  const done = t >= duration;
  const visible = useMemo(() => run.trace.filter((e) => e.t_ms <= t), [run.trace, t]);
  const items = useMemo(() => buildTrace(visible), [visible]);
  // Tool calls whose result has not "arrived" yet show as running.
  const result = done ? run.final : null;
  const prediction = useMemo(() => {
    const predicted = run.trace.find((e) => e.type === "tool_result" && e.name === "predict_vaccination" && e.ok);
    if (!predicted || predicted.t_ms > t || predicted.type !== "tool_result") return null;
    // The event normally carries the prediction; otherwise take it from the final result.
    if (predicted.risk_assessment) return fromRisk(predicted.risk_assessment, predicted.barriers ?? []);
    const r = run.final;
    return r?.risk_assessment ? fromRisk(r.risk_assessment, r.barriers ?? []) : null;
  }, [run, t]);

  const restart = () => {
    setT(0);
    setPlaying(true);
  };

  return (
    <div className="mx-auto max-w-7xl p-4 sm:p-6">
      <Link href="/history" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900">
        <ArrowLeft className="size-4" aria-hidden /> History
      </Link>
      <div className="mt-2 mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Run replay</h1>
          <p className="mt-0.5 font-mono text-xs text-slate-500">{run.id} · {formatDateTime(run.created_at)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={STATUS_TONE[run.status] ?? "slate"}>{run.status}</Badge>
          <Badge>{INTENT_LABEL[run.intent] ?? run.intent}</Badge>
          <Badge>{seconds(run.duration_ms)} · {run.llm_calls} model calls · {run.tool_calls} tool calls</Badge>
        </div>
      </div>

      <Notice tone="warning" className="mb-4">
        <span className="inline-flex items-center gap-1.5 font-medium"><Video className="size-4" aria-hidden /> Recorded run, not generated live.</span>{" "}
        This replays the stored trace of a past run at its original pace; nothing is sent to the model.
      </Notice>

      <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2">
        <Button size="sm" variant="primary" onClick={() => (done ? restart() : setPlaying((p) => !p))} aria-label={playing ? "Pause" : "Play"}>
          {playing ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
          {playing ? "Pause" : done ? "Replay" : "Play"}
        </Button>
        <Button size="sm" variant="ghost" onClick={restart}><RotateCcw className="size-4" aria-hidden /> Restart</Button>
        <Button size="sm" variant="ghost" onClick={() => { setT(duration); setPlaying(false); }}><FastForward className="size-4" aria-hidden /> Skip to end</Button>
        <div className="flex items-center gap-1" role="group" aria-label="Playback speed">
          {SPEEDS.map((s) => (
            <button key={s} type="button" aria-pressed={speed === s} onClick={() => setSpeed(s)}
              className={`rounded px-1.5 py-0.5 text-xs font-medium ${speed === s ? "bg-brand-100 text-brand-800" : "text-slate-500 hover:bg-slate-100"}`}>
              {s}×
            </button>
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={duration}
          step={100}
          value={t}
          onChange={(e) => { setT(Number(e.target.value)); setPlaying(false); }}
          aria-label="Position in the run"
          className="min-w-40 flex-1 accent-brand-700"
        />
        <span className="text-xs text-slate-600 tabular-nums">{seconds(t)} / {seconds(duration)}</span>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_27rem]">
        <div className="space-y-4">
          <Card title="Request">
            <p className="text-sm text-slate-800">{run.request.message}</p>
            <p className="mt-1 text-xs text-slate-500">
              Resident: {run.request.profile_id ?? (run.request.questionnaire ? "questionnaire attached" : "none")} · conversation{" "}
              <span className="font-mono">{run.session_id}</span>
            </p>
          </Card>
          <Card title={`Reasoning trace (${items.length} steps)`}>
            {items.length ? <TraceTimeline items={items} live={playing} /> : <p className="text-sm text-slate-500">Starting…</p>}
          </Card>
          {result ? (
            <Card title="Result"><ResultBody result={result} onCite={(n) => { setTab("evidence"); setHighlight({ n, key: Date.now() }); }} /></Card>
          ) : !run.final ? (
            <Notice tone="warning">This run has no stored result.</Notice>
          ) : null}
        </div>
        <section aria-label="Result details" className="h-[70dvh] rounded-lg border border-slate-200 bg-white shadow-sm xl:sticky xl:top-28">
          <ResultTabs
            result={result}
            prediction={prediction}
            tab={tab}
            onTab={setTab}
            highlight={highlight}
            scope={run.id}
            retrieved={done ? undefined : visible.flatMap((e) => (e.type === "tool_result" && e.passages ? e.passages : []))}
            running={!done}
          />
        </section>
      </div>
    </div>
  );
}
