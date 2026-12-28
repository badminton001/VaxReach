"""Tests for the feature sets, explanations, barrier codes and the saved model."""

import json

import numpy as np
import pandas as pd
import pytest
import sklearn
from sklearn.metrics import roc_auc_score

from ml import barriers as B
from ml import explain as E
from ml import features as F
from ml import modeling as M
from ml import personas as P
from ml import train as T
from ml.data import load_split
from ml.inference import Predictor
from ml.schema import feature_spec


@pytest.fixture(scope="module")
def split() -> tuple[pd.DataFrame, pd.DataFrame]:
    return load_split()


@pytest.fixture(scope="module")
def predictor() -> Predictor:
    return Predictor.load()


def test_online_feature_set():
    assert len(F.ONLINE_FEATURES) == 26
    assert not set(F.ONLINE_FEATURES) & {*F.ANONYMISED_FEATURES, *F.H1N1_ERA_FEATURES}
    assert all("h1n1" not in f for f in F.ONLINE_FEATURES)
    assert F.OTHER_LABEL not in F.ONLINE_FEATURES and F.TARGET not in F.ONLINE_FEATURES
    with pytest.raises(ValueError):
        F.resolve_features(["not_a_feature"])


def test_engineered_features_follow_the_selection():
    eng = F.engineered_for(F.ONLINE_FEATURES)
    assert "h1n1_attitude_score" not in eng and "doctor_recc_any" not in eng
    assert {"behavior_count", "seas_risk_x_effective", "n_missing"} <= set(eng)
    assert F.engineered_for(["age_group"]) == ["n_missing"]
    assert F.engineered_for(F.ONLINE_FEATURES, engineered=False) == []


def test_preprocessor_on_online_features(split):
    train, test = split
    prep = F.build_preprocessor(F.ONLINE_FEATURES, scale=False).fit(train)
    out = prep.transform(test)
    assert not out.isna().any().any()
    assert not any("h1n1" in c or "employment_industry" in c for c in out.columns)
    # n_missing counts blanks within the selected features only
    assert prep.transform(pd.DataFrame([{}]))["n_missing"].iloc[0] == 26
    # values of excluded questions cannot change the output
    changed = test.head(50).assign(h1n1_concern=3, hhs_geo_region="zzz")
    pd.testing.assert_frame_equal(prep.transform(changed), out.head(50))


def test_column_sources_cover_every_model_column(predictor):
    columns = predictor.metadata["model_columns"]
    sources = E.column_sources(columns)
    questions = set(E.question_list(predictor.features))
    for col in columns:
        assert set(sources[col]) <= questions
        assert sum(sources[col].values()) == pytest.approx(1.0)
    assert sources["seas_risk_x_effective"] == {
        "opinion_seas_risk": 0.5,
        "opinion_seas_vacc_effective": 0.5,
    }
    assert sources["behavior_count"] == {E.BEHAVIOR_GROUP: pytest.approx(1.0)}
    assert sources["n_missing"] == {E.UNANSWERED_GROUP: 1.0}
    # A question's own blank flag counts with the question.
    assert sources["doctor_recc_missing"] == {"doctor_recc_seasonal": 1.0}
    assert sources["health_insurance_missing"] == {"health_insurance": 1.0}
    assert sources["income_poverty_missing"] == {"income_poverty": 1.0}


@pytest.mark.parametrize("question", F.KEY_QUESTIONS)
def test_a_blank_key_question_shows_its_actual_effect(predictor, split, question):
    """Blanking a key question changes that question's displayed contribution by
    about as much as it changes the prediction, and leaves the "unanswered" group
    almost where it was. If the flag were counted in the "unanswered" group, a
    blank doctor question would show -0.27 log-odds against an actual -0.11,
    and the group would move +0.22 the other way."""
    _, test = split
    rows = test.loc[test[question].notna(), predictor.features]
    blank = rows.assign(**{question: np.nan})
    answered, _ = E.question_contributions(predictor.pipeline, rows)
    blanked, _ = E.question_contributions(predictor.pipeline, blank)

    def logit(p: np.ndarray) -> np.ndarray:
        return np.log(p / (1 - p))

    actual = (logit(predictor.predict_proba(blank)) - logit(predictor.predict_proba(rows))).mean()
    shown = (blanked[question] - answered[question]).mean()
    unanswered = (blanked[E.UNANSWERED_GROUP] - answered[E.UNANSWERED_GROUP]).mean()
    assert np.sign(shown) == np.sign(actual)
    assert abs(shown - actual) < 0.05
    assert abs(unanswered) < 0.05


def test_completeness_threshold_needs_the_bias_to_stay_small():
    from ml.missingness import completeness_threshold

    table = pd.DataFrame({"bias_pts": [-10.0, 1.0, 3.0, 1.5, -0.5, 0.0]}, index=range(1, 7))
    assert completeness_threshold(table, 2.0) == 4  # 2 is within 2 points, but 3 is not
    assert completeness_threshold(table, 0.1) == 6
    assert completeness_threshold(table, 20.0) == 1


def test_form_order_follows_importance_and_keeps_behaviours_together(predictor):
    ranked = [r["question"] for r in predictor.metadata["question_importance"]]
    order = E.form_order(predictor.features, ranked)
    assert sorted(order) == sorted(predictor.features)
    assert order[0] == ranked[0]
    positions = [order.index(b) for b in F.BEHAVIOR_FEATURES]
    assert positions == list(range(positions[0], positions[0] + len(F.BEHAVIOR_FEATURES)))


def test_a_sparse_questionnaire_does_not_blame_the_blank_doctor_question(predictor):
    """With only three answers, a blank doctor question's own share stays small."""
    result = predictor.predict_one(
        {"opinion_seas_vacc_effective": 4, "opinion_seas_risk": 2, "age_group": "35 - 44 Years"},
        top_n=30,
    )
    by_q = {f["feature"]: f for f in result["top_factors"]}
    assert by_q["doctor_recc_seasonal"]["value"] is None
    assert abs(by_q["doctor_recc_seasonal"]["contribution"]) < 0.06
    assert by_q["doctor_recc_seasonal"]["barrier_code"] is None


def test_contributions_add_up_to_the_prediction(predictor, split):
    _, test = split
    rows = test.head(40)
    contrib, base = E.question_contributions(predictor.pipeline, rows)
    p = predictor.predict_proba(rows)
    logit = np.log(p / (1 - p))
    np.testing.assert_allclose(base + contrib.sum(axis=1).to_numpy(), logit, atol=1e-6)


def test_barrier_config_is_consistent(predictor):
    cfg = B.load_barrier_config()
    codes = B.barrier_codes()
    assert cfg["fallback_code"] in codes
    actionable = set(B.question_to_barrier())
    assert actionable <= set(predictor.features)
    background = set(cfg["background_questions"]["questions"])
    assert not actionable & background
    assert actionable | background == set(E.question_list(predictor.features))
    assert {d["primary_barrier"] for d in P.PERSONA_DEFINITIONS.values()} <= set(codes)
    P.check_definitions()


def test_barrier_rule():
    assert B.barrier_for("opinion_seas_risk", 1, -0.4) == "low_perceived_risk"
    assert B.barrier_for("opinion_seas_risk", 1, 0.2) is None  # raises the probability
    assert B.barrier_for("opinion_seas_risk", 5, -0.1) is None  # answer is not a barrier
    assert B.barrier_for("doctor_recc_seasonal", None, -0.3) is None  # unanswered
    assert B.barrier_for("doctor_recc_seasonal", 0, -0.3) == "no_doctor_recommendation"
    assert B.barrier_for("age_group", "18 - 34 Years", -0.5) is None  # background


def test_saved_model_uses_online_features_only(predictor):
    meta = predictor.metadata
    assert meta["features"] == F.ONLINE_FEATURES
    assert set(meta["persona_features"]) - {"behavior_count"} <= set(F.ONLINE_FEATURES)
    assert [s["name"] for s in meta["feature_specs"]] == F.ONLINE_FEATURES
    assert not any(F.OTHER_LABEL in c or F.TARGET in c for c in meta["model_columns"])
    assert meta["metrics"]["test"]["roc_auc"] > 0.82
    assert meta["library_versions"]["scikit-learn"] == sklearn.__version__


def test_saved_model_reproduces_recorded_test_auc(predictor, split):
    _, test = split
    auc = roc_auc_score(test[F.TARGET], predictor.predict_proba(test))
    assert auc == pytest.approx(predictor.metadata["metrics"]["test"]["roc_auc"], abs=1e-4)


def test_predict_one_contract(predictor):
    out = predictor.predict_one(
        {
            "opinion_seas_vacc_effective": 2,
            "opinion_seas_risk": 1,
            "opinion_seas_sick_from_vacc": 5,
            "doctor_recc_seasonal": 0,
            "health_insurance": 0,
            "age_group": "18 - 34 Years",
            "h1n1_vaccine": 1,  # ignored: not a model feature
        }
    )
    assert 0 <= out["probability"] <= 1
    assert out["label"] == "unlikely_to_vaccinate" and out["risk_tier"] == "high_priority"
    assert out["threshold"] == T.DECISION["threshold"]
    assert set(out["barriers"]) <= set(B.barrier_codes())
    assert {"doubts_effectiveness", "low_perceived_risk", "no_doctor_recommendation"} <= set(
        out["barriers"]
    )
    expected_keys = {
        "feature",
        "label",
        "value",
        "contribution",
        "direction",
        "actionable",
        "barrier_code",
    }
    for f in out["top_factors"]:
        assert set(f) == expected_keys
        assert f["direction"] == ("increases" if f["contribution"] >= 0 else "decreases")
    assert out["persona"]["name"] == "Vaccine Skeptic"
    # every barrier comes with the question, the answer and the contribution behind it
    assert [d["code"] for d in out["barrier_details"]] == out["barriers"]
    details = {d["code"]: d for d in out["barrier_details"]}
    assert details["doubts_effectiveness"]["question"] == "opinion_seas_vacc_effective"
    assert details["doubts_effectiveness"]["value"] == 2
    assert all(d["contribution"] < 0 and d["label"] for d in out["barrier_details"])
    contributions = [d["contribution"] for d in out["barrier_details"]]
    assert contributions == sorted(contributions)
    assert out["input_completeness"] == pytest.approx(6 / 26, abs=1e-4)
    json.dumps(out)  # JSON-serialisable


def test_predict_one_handles_empty_and_unknown_input(predictor):
    empty = predictor.predict_one({})
    assert empty["input_completeness"] == 0
    assert empty["barriers"] == [B.load_barrier_config()["fallback_code"]]
    assert [d["code"] for d in empty["barrier_details"]] == empty["barriers"]
    assert empty["barrier_details"][0]["question"] is None
    assert empty["persona"] is None
    odd = predictor.predict_one({"race": "Unseen value", "age_group": None})
    assert 0 <= odd["probability"] <= 1


def test_persona_needs_two_opinion_answers(predictor):
    one = predictor.predict_one({"opinion_seas_risk": 1, "age_group": "65+ Years"})
    assert one["persona"] is None
    two = predictor.predict_one({"opinion_seas_risk": 1, "opinion_seas_vacc_effective": 5})
    assert two["persona"]["id"] in {0, 1, 2, 3}


def test_barrier_details_cover_barriers_outside_top_factors(predictor):
    answers = {
        "opinion_seas_vacc_effective": 4,
        "opinion_seas_risk": 2,
        "opinion_seas_sick_from_vacc": 4,
        "doctor_recc_seasonal": 0,
        "health_insurance": 0,
    }
    out = predictor.predict_one(answers, top_n=1)
    assert len(out["top_factors"]) == 1
    assert len(out["barrier_details"]) == len(out["barriers"]) > 1
    for d in out["barrier_details"]:
        assert d["value"] == answers[d["question"]]


def test_metadata_ranks_every_question(predictor):
    ranking = predictor.metadata["question_importance"]
    ranked = [r["question"] for r in ranking]
    assert ranked[:2] == ["opinion_seas_vacc_effective", "opinion_seas_risk"]
    values = [r["mean_abs_contribution"] for r in ranking]
    assert values == sorted(values, reverse=True) and len(ranked) == 21


def test_label_columns_do_not_change_predictions(predictor, split):
    _, test = split
    rows = test.head(30)
    flipped = rows.assign(h1n1_vaccine=1 - rows["h1n1_vaccine"], seasonal_vaccine=0)
    np.testing.assert_array_equal(predictor.predict_proba(rows), predictor.predict_proba(flipped))


def test_feature_spec_lists_legal_values():
    spec = feature_spec("opinion_seas_risk")
    assert [v["value"] for v in spec["values"]] == [1, 2, 3, 4, 5]
    assert feature_spec("age_group")["values"][0]["value"] == "18 - 34 Years"


def test_tiers_and_capacity_table():
    p = np.array([0.1, 0.3, 0.59, 0.6, 0.9])
    expected = ["high_priority", "medium_priority", "medium_priority", "low_priority"]
    assert M.assign_tier(p, 0.30, 0.60).tolist() == [*expected, "low_priority"]
    y = np.array([0, 0, 1, 1, 1])
    table = M.capacity_table(y, p, shares=(0.4,))
    assert table.loc[0, "precision_unvaccinated"] == 1.0


# --- Blank answers -------------------------------------------------------------


def test_engineered_features_can_exclude_indicators():
    eng = F.engineered_for(F.ONLINE_FEATURES, exclude=("doctor_recc_missing",))
    assert "doctor_recc_missing" not in eng and "health_insurance_missing" in eng
    with pytest.raises(ValueError):
        F.engineered_for(F.ONLINE_FEATURES, exclude=("no_such_feature",))
    prep = F.build_preprocessor(F.ONLINE_FEATURES, exclude_engineered=("doctor_recc_missing",))
    assert "doctor_recc_missing" not in prep.named_steps["engineer"].get_feature_names_out()


def test_random_blanker_blanks_only_while_fitting(split):
    from ml.missingness import RandomBlanker

    train, _ = split
    rows = train.head(2000)
    blanker = RandomBlanker(("doctor_recc_seasonal",), rate=0.5, random_state=1)
    blanked = blanker.fit_transform(rows)
    before = rows["doctor_recc_seasonal"].isna().mean()
    after = blanked["doctor_recc_seasonal"].isna().mean()
    assert 0.4 < after - before < 0.6
    pd.testing.assert_series_equal(blanked["health_insurance"], rows["health_insurance"])
    # repeatable, and the input frame is not modified
    again = RandomBlanker(("doctor_recc_seasonal",), 0.5, 1).fit_transform(rows)
    pd.testing.assert_frame_equal(again, blanked)
    assert rows["doctor_recc_seasonal"].isna().mean() == before
    # at scoring time it does nothing
    assert blanker.transform(rows) is rows


def test_saved_model_blank_handling(predictor, split):
    meta = predictor.metadata
    assert meta["model_version"] == T.MODEL_VERSION
    assert meta["blank_handling"]["questions"] == list(F.KEY_QUESTIONS)
    assert predictor.pipeline.steps[0][0] == "blank"
    keys = {s["name"] for s in meta["feature_specs"] if s["key_question"]}
    assert keys == set(F.KEY_QUESTIONS)
    # leaving a key question blank moves the estimate only a little
    effects = meta["blank_effects_test"]
    assert abs(effects["doctor_recc_seasonal"]["mean_change_pts"]) < 4
    assert abs(effects["health_insurance"]["mean_change_pts"]) < 4
    lo, hi = meta["metrics"]["test"]["roc_auc_ci95"]
    assert lo < meta["metrics"]["test"]["roc_auc"] < hi


def test_bootstrap_roc_auc():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 400)
    good = y + rng.normal(0, 0.8, 400)
    bad = y + rng.normal(0, 2.0, 400)
    ci = M.bootstrap_roc_auc(y, good, n_boot=200)
    assert ci["ci_low"] < ci["estimate"] < ci["ci_high"]
    diff = M.bootstrap_roc_auc(y, good, bad, n_boot=200)
    assert diff["estimate"] > 0 and diff["ci_low"] > 0
