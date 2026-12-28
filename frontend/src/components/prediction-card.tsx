"use client";

import { AlertTriangle, UserRound } from "lucide-react";

import { useReference } from "@/components/providers";
import { BARRIER_LABEL, LABEL_TEXT, TIER_HINT, TIER_LABEL, cn, percent } from "@/lib/format";
import type {
  BarrierDetail,
  Factor,
  FeatureSpec,
  Persona,
  PredictResponse,
  RiskAssessment,
} from "@/lib/types";
import { Badge, TIER_TONE } from "./ui";

/** One shape for both a /predict response and the agent's risk assessment. */
export interface PredictionView {
  probability: number;
  label: string;
  risk_tier: string;
  threshold?: number | null;
  persona?: Persona | null;
  input_completeness?: number | null;
  warnings: string[];
  top_factors: Factor[];
  barrier_details: BarrierDetail[];
  model_version?: string | null;
  prediction_id?: string | null;
  profile_id?: string | null;
  /** Where the score came from when it is not a stored prediction. */
  note?: string | null;
}

export function fromPredict(p: PredictResponse, profileId?: string | null): PredictionView {
  return { ...p, warnings: p.warnings ?? [], profile_id: profileId ?? null };
}

export function fromRisk(r: RiskAssessment, barriers: BarrierDetail[] = []): PredictionView {
  return {
    ...r,
    warnings: r.warnings ?? [],
    top_factors: r.top_factors ?? [],
    barrier_details: barriers,
  };
}

function answerLabel(features: FeatureSpec[] | undefined, name: string | null | undefined, value: unknown) {
  if (value === null || value === undefined) return null;
  const spec = features?.find((f) => f.name === name);
  const match = spec?.values.find((v) => String(v.value) === String(value));
  return match?.label ?? String(value);
}

export function ProbabilityBar({
  probability,
  threshold,
  tiers,
}: {
  probability: number;
  threshold?: number | null;
  tiers?: { high_below: number; low_from: number };
}) {
  const high = tiers?.high_below ?? 0.3;
  const low = tiers?.low_from ?? 0.6;
  return (
    <div>
      <div
        className="relative h-3 overflow-hidden rounded-full bg-slate-100"
        role="img"
        aria-label={`Probability of vaccinating ${percent(probability)}; tiers: high priority below ${percent(high)}, low priority from ${percent(low)}`}
      >
        <div className="absolute inset-y-0 left-0 bg-rose-100" style={{ width: `${high * 100}%` }} />
        <div className="absolute inset-y-0 bg-amber-100" style={{ left: `${high * 100}%`, width: `${(low - high) * 100}%` }} />
        <div className="absolute inset-y-0 right-0 bg-emerald-100" style={{ left: `${low * 100}%` }} />
        <div
          className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-slate-900 shadow"
          style={{ left: `${Math.min(Math.max(probability, 0.01), 0.99) * 100}%` }}
        />
      </div>
      <div className="relative mt-1 h-4 text-xs text-slate-500 tabular-nums">
        <span className="absolute left-0">0%</span>
        <span className="absolute -translate-x-1/2" style={{ left: `${high * 100}%` }}>
          {percent(high)}
        </span>
        <span className="absolute -translate-x-1/2" style={{ left: `${low * 100}%` }}>
          {percent(low)}
          {threshold === low && " · threshold"}
        </span>
        <span className="absolute right-0">100%</span>
      </div>
    </div>
  );
}

/** Contributions are log-odds (direction and relative size only, not percentage points). */
export function ContributionChart({ factors, features }: { factors: Factor[]; features?: FeatureSpec[] }) {
  const max = Math.max(...factors.map((f) => Math.abs(f.contribution)), 0.0001);
  return (
    <div>
      <ul className="space-y-2" aria-label="Main factors behind the prediction">
        {factors.map((f) => {
          const width = (Math.abs(f.contribution) / max) * 50;
          const up = f.contribution >= 0;
          const answer = answerLabel(features, f.feature, f.value);
          return (
            <li key={f.feature} className="text-xs">
              <div className="flex items-baseline justify-between gap-2">
                <span className="min-w-0 text-slate-700">
                  {f.label}
                  {!f.actionable && (
                    <span className="ml-1 rounded bg-slate-100 px-1 text-xs text-slate-600">background</span>
                  )}
                </span>
                <span className={cn("shrink-0 tabular-nums", up ? "text-emerald-700" : "text-rose-700")}>
                  {up ? "raises" : "lowers"} {up ? "+" : "−"}
                  {Math.abs(f.contribution).toFixed(2)}
                </span>
              </div>
              {answer && <div className="text-xs text-slate-500">Answer: {answer}</div>}
              <div className="relative mt-1 h-2.5 rounded bg-slate-50" aria-hidden>
                <div className="absolute inset-y-0 left-1/2 w-px bg-slate-300" />
                <div
                  className={cn(
                    "absolute inset-y-0 rounded",
                    up ? "left-1/2" : "right-1/2",
                    f.actionable
                      ? up
                        ? "bg-emerald-500"
                        : "bg-rose-500"
                      : up
                        ? "bg-[repeating-linear-gradient(135deg,var(--color-emerald-300)_0_3px,var(--color-emerald-100)_3px_6px)]"
                        : "bg-[repeating-linear-gradient(135deg,var(--color-rose-300)_0_3px,var(--color-rose-100)_3px_6px)]",
                  )}
                  style={{ width: `${width}%` }}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-xs text-slate-500">
        Bar length shows each answer&apos;s relative pull on the prediction (SHAP contributions in log-odds, not
        percentage points). Solid bars are answers outreach can change; striped bars are background factors.
      </p>
    </div>
  );
}

export function PredictionCard({ view, compact = false }: { view: PredictionView; compact?: boolean }) {
  const { modelInfo } = useReference();
  const warnings = view.warnings.map((w) => modelInfo?.warnings?.[w] ?? w);
  return (
    <div className="space-y-4">
      <div>
        <div className="text-xs text-slate-500">Predicted probability of getting the seasonal flu vaccine</div>
        <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-3xl font-semibold text-slate-900 tabular-nums">{percent(view.probability)}</span>
          <span className="text-sm text-slate-600">{LABEL_TEXT[view.label] ?? view.label}</span>
          <Badge tone={TIER_TONE[view.risk_tier] ?? "slate"} className="ml-auto self-center text-sm">
            {TIER_LABEL[view.risk_tier] ?? view.risk_tier}
          </Badge>
        </div>
        <div className="mt-0.5 text-right text-xs text-slate-500">{TIER_HINT[view.risk_tier]}</div>
      </div>
      <ProbabilityBar probability={view.probability} threshold={view.threshold} tiers={modelInfo?.decision.tiers} />

      {typeof view.input_completeness === "number" && (
        <div className="text-xs text-slate-600">
          Questionnaire completeness:{" "}
          <span className="font-medium tabular-nums">{percent(view.input_completeness)}</span>
          {modelInfo && <> of {modelInfo.input_rules.n_questions} questions</>}
        </div>
      )}
      {warnings.length > 0 && (
        <ul className="space-y-1">
          {warnings.map((w) => (
            <li key={w} className="flex gap-1.5 rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {w}
            </li>
          ))}
        </ul>
      )}

      {view.barrier_details.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-slate-600">Barriers (main first)</h3>
          <ul className="mt-1.5 space-y-1.5">
            {view.barrier_details.map((b, i) => (
              <li key={b.code} className="flex items-start gap-2 text-sm">
                <span
                  className={cn(
                    "mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                    i === 0 ? "bg-rose-600 text-white" : "bg-slate-200 text-slate-700",
                  )}
                >
                  {i + 1}
                </span>
                <div className="min-w-0">
                  <div className="text-slate-800">{BARRIER_LABEL[b.code] ?? b.label}</div>
                  {b.question && (
                    <div className="text-xs text-slate-500">
                      Answer: {answerLabel(modelInfo?.features, b.question, b.value) ?? "not answered"}
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {view.persona && (
        <div className="rounded-md border border-violet-200 bg-violet-50/60 p-3">
          <div className="flex items-center gap-1.5 text-sm font-medium text-violet-900">
            <UserRound className="size-4" aria-hidden /> Persona: {view.persona.name}
          </div>
          {!compact && <p className="mt-1 text-xs text-violet-900/80">{view.persona.description}</p>}
          <p className="mt-1 text-xs text-violet-900">
            <span className="font-medium">Tone:</span> {view.persona.outreach_tone}
          </p>
        </div>
      )}

      {view.top_factors.length > 0 && (
        <div>
          <h3 className="mb-1.5 text-xs font-semibold text-slate-600">Main factors</h3>
          <ContributionChart factors={view.top_factors} features={modelInfo?.features} />
        </div>
      )}

      <p className="text-xs text-slate-500">
        {view.model_version}
        {view.prediction_id && <> · {view.prediction_id}</>}
        {view.note && <> · {view.note}</>}
      </p>
    </div>
  );
}
