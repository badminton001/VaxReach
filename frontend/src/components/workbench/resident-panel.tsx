"use client";

import { Check, ClipboardList, Gauge, Paperclip, Users } from "lucide-react";
import { useMemo, useState } from "react";

import { useHealth, useReference } from "@/components/providers";
import { fromPredict } from "@/components/prediction-card";
import { Button, Disclosure, ErrorNotice, Notice, Spinner, Tabs } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { cn } from "@/lib/format";
import type { Answers, FeatureSpec, PredictResponse, Profile } from "@/lib/types";
import type { AttachedResident, WorkbenchDispatch } from "./state";

const TOP_QUESTIONS = 8;

export function ResidentPanel({ attached, dispatch }: { attached: AttachedResident | null; dispatch: WorkbenchDispatch }) {
  const [tab, setTab] = useState<"samples" | "form">(attached?.kind === "questionnaire" ? "form" : "samples");
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 px-4 pt-3">
        <h2 className="text-sm font-semibold text-slate-800">1 · Resident</h2>
        <p className="mt-0.5 text-xs text-slate-500">Pick a sample resident or fill in the questionnaire, then attach it to the conversation.</p>
      </div>
      <Tabs
        className="mt-2 shrink-0 px-2"
        label="Resident source"
        value={tab}
        onChange={(t) => setTab(t as "samples" | "form")}
        tabs={[
          { id: "samples", label: <><Users className="size-4" aria-hidden /> Sample residents</> },
          { id: "form", label: <><ClipboardList className="size-4" aria-hidden /> Questionnaire</> },
        ]}
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        {tab === "samples" ? <SampleList attached={attached} dispatch={dispatch} /> : <QuestionnaireForm attached={attached} dispatch={dispatch} />}
      </div>
    </div>
  );
}

function useScore(dispatch: WorkbenchDispatch) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const score = async (request: () => Promise<PredictResponse>, profileId: string | null) => {
    setBusy(true);
    setError(null);
    try {
      dispatch({ type: "scored", view: fromPredict(await request(), profileId) });
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, score };
}

function SampleList({ attached, dispatch }: { attached: AttachedResident | null; dispatch: WorkbenchDispatch }) {
  const { profiles, modelInfo, error, loading, reload } = useReference();
  const { capability } = useHealth();
  const { busy, error: scoreError, score } = useScore(dispatch);
  const prediction = capability("prediction");
  const selectedId = attached?.kind === "profile" ? attached.id : null;
  const selected = profiles?.find((p) => p.id === selectedId) ?? null;

  if (error && !profiles) return <ErrorNotice error={error} title="Could not load the sample residents" onRetry={reload} />;
  if (loading && !profiles) return <Spinner label="Loading sample residents…" />;
  if (!profiles?.length) return <p className="text-sm text-slate-500">No sample residents are available.</p>;

  return (
    <div className="space-y-3">
      <ul className="space-y-1.5" aria-label="Sample residents">
        {profiles.map((p) => {
          const on = p.id === selectedId;
          return (
            <li key={p.id}>
              <button
                type="button"
                aria-pressed={on}
                onClick={() => dispatch({ type: "attach", resident: on ? null : { kind: "profile", id: p.id, name: p.name, summary: p.summary } })}
                className={cn(
                  "flex w-full items-center gap-2 rounded-md border px-2.5 py-2 text-left transition-colors",
                  on ? "border-brand-600 bg-brand-50 ring-1 ring-brand-600" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50",
                )}
              >
                <span className={cn("font-mono text-xs font-semibold", on ? "text-brand-800" : "text-slate-500")}>{p.id}</span>
                <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{p.summary}</span>
                {on && <Check className="size-4 shrink-0 text-brand-700" aria-label="attached" />}
              </button>
            </li>
          );
        })}
      </ul>
      {selected && (
        <div className="space-y-2 rounded-md border border-slate-200 bg-white p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-medium text-slate-800">
              {selected.id} · {selected.name}
            </span>
          </div>
          <KeyAnswers profile={selected} features={modelInfo?.features} />
          <Button
            variant="primary"
            size="sm"
            loading={busy}
            disabled={!prediction.available}
            title={prediction.available ? undefined : (prediction.reason ?? undefined)}
            onClick={() => score(() => api.post<PredictResponse>(`/api/v1/profiles/${selected.id}/predict`, {}), selected.id)}
          >
            <Gauge className="size-4" aria-hidden /> Score this resident
          </Button>
          {!prediction.available && <p className="text-xs text-slate-500">{prediction.reason}</p>}
          {scoreError && <ErrorNotice error={scoreError} compact />}
        </div>
      )}
    </div>
  );
}

function KeyAnswers({ profile, features }: { profile: Profile; features?: FeatureSpec[] }) {
  if (!features) return null;
  const top = [...features].sort((a, b) => a.rank - b.rank).slice(0, TOP_QUESTIONS);
  return (
    <dl className="grid grid-cols-1 gap-y-1 text-xs">
      {top.map((f) => {
        const v = (profile.answers as Answers)[f.name];
        const label = f.values.find((x) => String(x.value) === String(v))?.label;
        return (
          <div key={f.name} className="flex justify-between gap-2">
            <dt className="min-w-0 truncate text-slate-500" title={f.question}>
              {f.question}
            </dt>
            <dd className="shrink-0 font-medium text-slate-800">{label ?? <span className="text-slate-500">–</span>}</dd>
          </div>
        );
      })}
    </dl>
  );
}

function QuestionSelect({
  feature,
  value,
  onChange,
}: {
  feature: FeatureSpec;
  value: number | string | undefined;
  onChange: (v: number | string | undefined) => void;
}) {
  const id = `q-${feature.name}`;
  return (
    <div>
      <label htmlFor={id} className="flex items-start justify-between gap-2 text-xs text-slate-700">
        <span>{feature.question}</span>
        <span className="flex shrink-0 flex-col items-end gap-0.5">
          {feature.key_question && (
            <span
              className="rounded bg-amber-50 px-1 text-xs font-medium text-amber-900 ring-1 ring-amber-200 ring-inset"
              title="Please ask: leaving this blank makes the estimate less certain"
            >
              please ask
            </span>
          )}
          {feature.actionable && (
            <span className="rounded bg-brand-50 px-1 text-xs font-medium text-brand-800" title="Outreach can address this answer">
              outreach can change
            </span>
          )}
        </span>
      </label>
      <select
        id={id}
        value={value === undefined ? "" : String(value)}
        onChange={(e) => {
          const raw = e.target.value;
          if (raw === "") return onChange(undefined);
          const match = feature.values.find((v) => String(v.value) === raw);
          onChange(match ? match.value : raw);
        }}
        className={cn(
          "mt-1 w-full rounded-md border bg-white px-2 py-1.5 text-sm",
          value === undefined ? "border-slate-300 text-slate-500" : "border-slate-400 text-slate-900",
        )}
      >
        <option value="">— not answered —</option>
        {feature.values.map((v) => (
          <option key={String(v.value)} value={String(v.value)}>
            {v.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function QuestionnaireForm({ attached, dispatch }: { attached: AttachedResident | null; dispatch: WorkbenchDispatch }) {
  const { modelInfo, profiles, error, reload } = useReference();
  const { capability } = useHealth();
  const { busy, error: scoreError, score } = useScore(dispatch);
  // No question is pre-filled: a default answer would answer for the resident and
  // change the prediction. Only "fill from a sample" fills it.
  const [answers, setAnswers] = useState<Answers>(attached?.kind === "questionnaire" ? attached.answers : {});
  // The most important questions first; the key questions (a blank moves the estimate
  // most; see docs/design-decisions.md) are always among them.
  const { top, rest } = useMemo(() => {
    const sorted = [...(modelInfo?.features ?? [])].sort((a, b) => a.rank - b.rank);
    const first = sorted.filter((f, i) => i < TOP_QUESTIONS || f.key_question);
    return { top: first, rest: sorted.filter((f) => !first.includes(f)) };
  }, [modelInfo]);

  if (error && !modelInfo) return <ErrorNotice error={error} title="Could not load the questionnaire" onRetry={reload} />;
  if (!modelInfo) return <Spinner label="Loading the questionnaire…" />;

  const answered = Object.keys(answers).length;
  const required = modelInfo.input_rules.requires_one_of;
  const hasRequired = required.some((q) => q in answers);
  const lowCompleteness = answered > 0 && answered < modelInfo.input_rules.low_completeness_below;
  const blankKeys = top.filter((f) => f.key_question && !(f.name in answers));
  const prediction = capability("prediction");
  const isAttached = attached?.kind === "questionnaire" && JSON.stringify(attached.answers) === JSON.stringify(answers);

  const set = (name: string, v: number | string | undefined) =>
    setAnswers((a) => {
      const next = { ...a };
      if (v === undefined) delete next[name];
      else next[name] = v;
      return next;
    });

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        void score(() => api.post<PredictResponse>("/api/v1/predict", answers), null);
      }}
    >
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="fill-sample" className="text-xs text-slate-600">
          Fill from
        </label>
        <select
          id="fill-sample"
          value=""
          onChange={(e) => {
            const p = profiles?.find((x) => x.id === e.target.value);
            if (p) setAnswers({ ...(p.answers as Answers) });
          }}
          className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs"
        >
          <option value="">a sample resident…</option>
          {profiles?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.id} · {p.summary}
            </option>
          ))}
        </select>
        <Button size="sm" variant="ghost" onClick={() => setAnswers({})} disabled={answered === 0}>
          Clear
        </Button>
      </div>

      <div>
        <div className="flex justify-between text-xs text-slate-600">
          <span>
            {answered} of {modelInfo.input_rules.n_questions} answered
          </span>
          <span className="tabular-nums">{Math.round((answered / modelInfo.input_rules.n_questions) * 100)}%</span>
        </div>
        <div className="mt-1 h-1.5 rounded-full bg-slate-100" aria-hidden>
          <div className="h-full rounded-full bg-brand-600" style={{ width: `${(answered / modelInfo.input_rules.n_questions) * 100}%` }} />
        </div>
      </div>

      <fieldset className="space-y-3">
        <legend className="text-xs font-semibold text-slate-600">Most important questions</legend>
        {top.map((f) => (
          <QuestionSelect key={f.name} feature={f} value={answers[f.name]} onChange={(v) => set(f.name, v)} />
        ))}
      </fieldset>
      <Disclosure summary={`${rest.length} more questions (behaviour, health, household, background)`}>
        <fieldset className="space-y-3">
          <legend className="sr-only">Other questions</legend>
          {rest.map((f) => (
            <QuestionSelect key={f.name} feature={f} value={answers[f.name]} onChange={(v) => set(f.name, v)} />
          ))}
        </fieldset>
      </Disclosure>

      {answered > 0 && !hasRequired && (
        <Notice tone="warning">
          Answer at least one of: vaccine effectiveness, risk from flu, worry about side effects, doctor&apos;s recommendation or
          health insurance. Without them the model has nothing to work with.
        </Notice>
      )}
      {answered > 0 && hasRequired && blankKeys.length > 0 && (
        <Notice tone="info">
          {modelInfo.warnings.key_question_unanswered ??
            `Not answered yet: ${blankKeys.map((f) => f.question.toLowerCase()).join("; ")}. Ask if you can.`}
        </Notice>
      )}
      {lowCompleteness && hasRequired && (
        <Notice tone="info">{modelInfo.warnings.low_completeness ?? "Few questions are answered; the prediction is less reliable."}</Notice>
      )}

      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          loading={busy}
          disabled={!hasRequired || !prediction.available}
          title={prediction.available ? undefined : (prediction.reason ?? undefined)}
        >
          <Gauge className="size-4" aria-hidden /> Score
        </Button>
        <Button
          variant="primary"
          size="sm"
          disabled={!hasRequired || isAttached}
          onClick={() => dispatch({ type: "attach", resident: { kind: "questionnaire", answers: { ...answers }, answered } })}
        >
          <Paperclip className="size-4" aria-hidden /> {isAttached ? "Attached" : attached?.kind === "questionnaire" ? "Update attachment" : "Attach to chat"}
        </Button>
      </div>
      {scoreError && <ErrorNotice error={scoreError} compact />}
    </form>
  );
}
