"""Tests for the shared preprocessing pipeline, the split and the persona model."""

import numpy as np
import pandas as pd
import pytest

from ml import data as mldata
from ml import features as F
from ml import personas as P


@pytest.fixture(scope="module")
def split() -> tuple[pd.DataFrame, pd.DataFrame]:
    return mldata.load_split()


@pytest.fixture(scope="module")
def fitted(split):
    train, _ = split
    return F.build_preprocessor().fit(train[F.RAW_FEATURES])


def test_feature_lists_are_consistent():
    assert len(F.RAW_FEATURES) == 35
    assert len(set(F.RAW_FEATURES)) == 35
    assert F.TARGET not in F.RAW_FEATURES
    assert F.OTHER_LABEL not in F.RAW_FEATURES
    assert F.ID_COL not in F.RAW_FEATURES


def test_persisted_split_matches_recomputed_split(split):
    train, test = split
    re_train, re_test = mldata.make_split(mldata.load_raw())
    assert train[F.ID_COL].tolist() == re_train[F.ID_COL].tolist()
    assert test[F.ID_COL].tolist() == re_test[F.ID_COL].tolist()
    assert set(train[F.ID_COL]).isdisjoint(test[F.ID_COL])
    assert len(train) + len(test) == 26707
    assert abs(train[F.TARGET].mean() - test[F.TARGET].mean()) < 0.001


def test_raw_data_has_no_illegal_values():
    assert F.validate_values(mldata.load_raw())["n_illegal"].sum() == 0


def test_validate_values_flags_bad_input():
    bad = pd.DataFrame({"opinion_seas_risk": [6.0], "health_worker": [2.0], "sex": ["Other"]})
    report = F.validate_values(bad).set_index("feature")["n_illegal"]
    assert report.to_dict() == {"health_worker": 1, "opinion_seas_risk": 1, "sex": 1}


def test_preprocessor_output_is_complete_and_label_free(split, fitted):
    train, test = split
    out = fitted.transform(test[F.RAW_FEATURES])
    assert out.shape[0] == len(test)
    assert not out.isna().any().any()
    assert not any(F.OTHER_LABEL in c or F.TARGET in c for c in out.columns)
    assert list(out.columns) == list(fitted.transform(train[F.RAW_FEATURES].head(3)).columns)


def test_preprocessor_ignores_label_columns_in_input(split, fitted):
    train, _ = split
    with_labels = fitted.transform(train.head(20))
    without = fitted.transform(train[F.RAW_FEATURES].head(20))
    pd.testing.assert_frame_equal(with_labels, without)


def test_preprocessor_accepts_partial_and_unseen_input(fitted):
    rows = pd.DataFrame(
        [{}, {"age_group": "65+ Years", "race": "Unseen", "employment_industry": "zzz"}]
    )
    out = fitted.transform(rows)
    assert out.shape[0] == 2
    assert not out.isna().any().any()


def test_engineered_features():
    row = pd.DataFrame(
        [
            {
                "behavioral_wash_hands": 1,
                "behavioral_face_mask": 1,
                "opinion_seas_vacc_effective": 5,
                "opinion_seas_risk": 4,
                "opinion_seas_sick_from_vacc": 2,
                "doctor_recc_seasonal": 1,
                "household_adults": 1,
                "household_children": 2,
            }
        ]
    )
    out = F.FeatureEngineer().fit_transform(row).iloc[0]
    assert out["behavior_count"] == 2
    assert out["seas_attitude_score"] == 7
    assert out["seas_risk_x_effective"] == 20
    assert out["doctor_recc_seas_x_effective"] == 5
    assert out["household_size"] == 4
    assert out["health_insurance_missing"] == 1
    assert out["doctor_recc_missing"] == 0
    assert out["n_missing"] == 35 - 8


def test_persona_artifacts_load_and_predict(split):
    train, _ = split
    model = P.PersonaModel.load()
    meta = P.load_persona_meta()
    ids = model.predict(train.head(500))
    assert set(np.unique(ids)) <= set(range(P.N_PERSONAS))
    assert [p["id"] for p in meta["personas"]] == list(range(P.N_PERSONAS))
    rates = [p["train_seasonal_vaccine_rate"] for p in meta["personas"]]
    assert rates == sorted(rates)
    assert model.predict(pd.DataFrame([{}])).shape == (1,)


def test_persona_assignment_matches_definitions():
    model = P.PersonaModel.load()
    skeptic = {
        "opinion_seas_vacc_effective": 1,
        "opinion_seas_risk": 1,
        "opinion_seas_sick_from_vacc": 2,
    }
    confident = {
        "opinion_seas_vacc_effective": 5,
        "opinion_seas_risk": 4,
        "opinion_seas_sick_from_vacc": 1,
        "behavioral_wash_hands": 1,
        "behavioral_avoidance": 1,
        "behavioral_touch_face": 1,
        "behavioral_large_gatherings": 1,
    }
    wary = {**confident, "opinion_seas_sick_from_vacc": 5}
    assert model.predict(pd.DataFrame([skeptic, confident, wary])).tolist() == [0, 3, 2]
