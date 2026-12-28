"""Loading the raw NHFS data and creating / loading the train-test split."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

from ml.features import ID_COL, LABEL_COLS, RAW_FEATURES, TARGET

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

SEED = 42
TEST_SIZE = 0.2


def load_raw() -> pd.DataFrame:
    """Return the labelled survey data: id, 35 features and both labels."""
    features = pd.read_csv(RAW_DIR / "training_set_features.csv")
    labels = pd.read_csv(RAW_DIR / "training_set_labels.csv")
    if not features[ID_COL].equals(labels[ID_COL]):
        raise ValueError("feature and label files are not aligned on respondent_id")
    return features.merge(labels, on=ID_COL, validate="one_to_one")


def make_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stratified 80/20 hold-out split on the main target, fixed seed."""
    train, test = train_test_split(df, test_size=TEST_SIZE, random_state=SEED, stratify=df[TARGET])
    return train.sort_values(ID_COL).reset_index(drop=True), test.sort_values(ID_COL).reset_index(
        drop=True
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_split() -> dict:
    """Create ``data/processed/{train,test}.csv`` and ``split_info.json``."""
    train, test = make_split(load_raw())
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    train.to_csv(PROCESSED_DIR / "train.csv", index=False, lineterminator="\n")
    test.to_csv(PROCESSED_DIR / "test.csv", index=False, lineterminator="\n")
    info = {
        "method": "sklearn.model_selection.train_test_split, stratified on seasonal_vaccine",
        "seed": SEED,
        "test_size": TEST_SIZE,
        "train": {
            "rows": len(train),
            "positive_rate": round(float(train[TARGET].mean()), 4),
            "sha256": _sha256(PROCESSED_DIR / "train.csv"),
        },
        "test": {
            "rows": len(test),
            "positive_rate": round(float(test[TARGET].mean()), 4),
            "sha256": _sha256(PROCESSED_DIR / "test.csv"),
        },
        "columns": [ID_COL, *RAW_FEATURES, *LABEL_COLS],
    }
    (PROCESSED_DIR / "split_info.json").write_text(
        json.dumps(info, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return info


def load_split() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load the persisted split (run ``python -m ml.data`` first)."""
    return (
        pd.read_csv(PROCESSED_DIR / "train.csv"),
        pd.read_csv(PROCESSED_DIR / "test.csv"),
    )


if __name__ == "__main__":
    print(json.dumps(write_split(), indent=2))
