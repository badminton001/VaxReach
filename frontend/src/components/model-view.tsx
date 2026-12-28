"use client";

import { AlertTriangle, ShieldAlert } from "lucide-react";

import { useReference } from "@/components/providers";
import { Badge, Card, ErrorNotice, PageHeader, Spinner, Stat, TIER_TONE } from "@/components/ui";
import { TIER_LABEL, percent } from "@/lib/format";

export function ModelView() {
  const { modelInfo: m, error, reload } = useReference();
  if (error && !m) return <div className="mx-auto max-w-5xl p-6"><ErrorNotice error={error} title="Could not load the model information" onRetry={reload} /></div>;
  if (!m) return <div className="p-6"><Spinner /></div>;
  const test = m.metrics.test;
  const maxImportance = Math.max(...m.features.map((f) => f.importance), 0.0001);
  const features = [...m.features].sort((a, b) => a.rank - b.rank);

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
      <PageHeader
        title="Model & data"
        description={`${m.algorithm}, predicting whether a resident gets the seasonal flu vaccine (${m.target}). Version ${m.model_version}.`}
      />

      <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        <ShieldAlert className="mt-0.5 size-5 shrink-0" aria-hidden />
        <div>
          <p className="font-semibold">{m.disclaimer}</p>
          <p className="mt-1">The prediction helps decide whom to contact first and what to talk about. It is never a reason to refuse anyone a service.</p>
        </div>
      </div>

      <section aria-labelledby="metrics">
        <h2 id="metrics" className="mb-2 text-sm font-semibold text-slate-800">Performance on the held-out test set</h2>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="ROC-AUC" value={test.roc_auc.toFixed(3)} hint={`cross-validation ${m.metrics.cv.roc_auc.toFixed(3)} ± ${m.metrics.cv.roc_auc_sd?.toFixed(3)}`} />
          <Stat label="PR-AUC" value={test.pr_auc.toFixed(3)} />
          <Stat label="Brier score" value={test.brier.toFixed(3)} hint="lower is better" />
          <Stat label="Calibration error (ECE)" value={test.ece.toFixed(3)} />
          <Stat label="Unvaccinated found (recall)" value={percent(test.at_threshold.recall_unvaccinated, 1)} hint={`at threshold ${m.decision.threshold}`} />
          <Stat label="Flagged who were unvaccinated (precision)" value={percent(test.at_threshold.precision_unvaccinated, 1)} />
        </div>
        <p className="mt-2 text-xs text-slate-500">
          Trained on {m.training_data.rows.toLocaleString()} survey respondents ({percent(m.training_data.positive_rate, 1)} vaccinated). A resident is
          flagged as unlikely to vaccinate below a probability of {m.decision.threshold}
          {m.decision.cost_ratio_missed_vs_unneeded_contact &&
            `, chosen assuming that missing an unvaccinated person costs ${m.decision.cost_ratio_missed_vs_unneeded_contact} times as much as an unneeded contact (an assumption, not a measured cost)`}
          .
        </p>
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Outreach priority tiers (test set)">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr>
                <th scope="col" className="pb-1 font-medium">Tier</th>
                <th scope="col" className="pb-1 font-medium">Probability</th>
                <th scope="col" className="pb-1 text-right font-medium">Share</th>
                <th scope="col" className="pb-1 text-right font-medium">Actually vaccinated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(["high_priority", "medium_priority", "low_priority"] as const).map((t) => {
                const row = test.tiers[t];
                const range =
                  t === "high_priority" ? `< ${m.decision.tiers.high_below}` : t === "low_priority" ? `≥ ${m.decision.tiers.low_from}` : `${m.decision.tiers.high_below}–${m.decision.tiers.low_from}`;
                return (
                  <tr key={t}>
                    <td className="py-1.5"><Badge tone={TIER_TONE[t]}>{TIER_LABEL[t]}</Badge></td>
                    <td className="py-1.5 text-slate-600 tabular-nums">{range}</td>
                    <td className="py-1.5 text-right tabular-nums">{percent(row?.share)}</td>
                    <td className="py-1.5 text-right tabular-nums">{percent(row?.observed_vaccination_rate)} <span className="text-xs text-slate-500">(predicted {percent(row?.mean_predicted)})</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-slate-500">Predicted and observed rates agree within each tier: the probabilities are well calibrated.</p>
        </Card>
        <Card title="How predictions are explained">
          <p className="text-sm text-slate-700">{m.explanations.method}.</p>
          <p className="mt-1 text-sm text-slate-700">Unit: {m.explanations.unit}. The interface shows direction and relative size, not percentage points.</p>
          <p className="mt-3 text-sm text-slate-700">
            All {m.input_rules.n_questions} questions are optional. At least one of the five questions outreach can act on must be answered; fewer
            than {m.input_rules.low_completeness_below} answers trigger a warning, and the persona needs at least {m.input_rules.persona_min_opinion_answers} opinion
            answers.
          </p>
        </Card>
      </div>

      <Card title={`Questionnaire (${m.features.length} questions, by importance)`} bodyClassName="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">#</th>
                <th scope="col" className="px-4 py-2 font-medium">Question</th>
                <th scope="col" className="w-48 px-4 py-2 font-medium">Importance</th>
                <th scope="col" className="px-4 py-2 font-medium">Barrier it signals</th>
                <th scope="col" className="px-4 py-2 font-medium">Answers</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {features.map((f) => (
                <tr key={f.name}>
                  <td className="px-4 py-1.5 text-slate-500 tabular-nums">{f.rank}</td>
                  <td className="px-4 py-1.5 text-slate-800">
                    {f.question}
                    {!f.actionable && <span className="ml-1 rounded bg-slate-100 px-1 text-xs text-slate-600">background</span>}
                  </td>
                  <td className="px-4 py-1.5">
                    <div className="flex items-center gap-2">
                      <div className="h-2 flex-1 rounded bg-slate-100" aria-hidden>
                        <div className="h-full rounded bg-brand-600" style={{ width: `${(f.importance / maxImportance) * 100}%` }} />
                      </div>
                      <span className="w-10 text-right text-xs text-slate-500 tabular-nums">{f.importance.toFixed(2)}</span>
                    </div>
                  </td>
                  <td className="px-4 py-1.5 text-xs text-slate-600">{f.barrier_code ? m.barrier_codes.find((b) => b.code === f.barrier_code)?.label : "–"}</td>
                  <td className="px-4 py-1.5 text-xs text-slate-500">{f.values.map((v) => v.label).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Barrier codes">
          <ul className="space-y-2.5">
            {m.barrier_codes.map((b) => (
              <li key={b.code}>
                <div className="flex flex-wrap items-center gap-1.5 text-sm font-medium text-slate-800">
                  {b.label} <code className="font-mono text-xs font-normal text-slate-500">{b.code}</code>
                  {b.is_fallback && <Badge>fallback</Badge>}
                </div>
                <p className="text-xs text-slate-600">{b.description}</p>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Personas (from clustering the survey answers)">
          <ul className="space-y-3">
            {m.personas.map((p) => (
              <li key={p.id}>
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-sm font-medium text-slate-800">{p.name}</span>
                  <span className="text-xs text-slate-500">{percent(p.train_share)} of respondents · {percent(p.train_seasonal_vaccine_rate)} vaccinated</span>
                </div>
                <p className="text-xs text-slate-600">{p.description}</p>
                <p className="mt-0.5 text-xs text-slate-700"><span className="font-medium">Tone:</span> {p.outreach_tone}</p>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card title="Limitations">
        <ul className="space-y-1.5">
          {m.limitations.map((l, i) => (
            <li key={i} className="flex gap-2 text-sm text-slate-700">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
              {l}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-slate-500">
          Data: CDC National 2009 H1N1 Flu Survey public-use data, as prepared by DrivenData for the &quot;Flu Shot Learning&quot; challenge. Libraries:{" "}
          {Object.entries(m.library_versions).map(([k, v]) => `${k} ${v}`).join(", ")}.
        </p>
      </Card>
    </div>
  );
}
