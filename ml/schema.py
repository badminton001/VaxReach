"""Human-readable description of every questionnaire item.

Wording follows the NHFS public-use documentation as summarised by DrivenData.
The metadata saved next to the model embeds this, and the backend uses it to
validate requests and to let the front end render the form.
"""

from __future__ import annotations

from ml.features import (
    BINARY_FEATURES,
    KEY_QUESTIONS,
    NOMINAL_CATEGORIES,
    ORDINAL_CATEGORIES,
    ORDINAL_NUMERIC_RANGES,
)

YES_NO = {0: "No", 1: "Yes"}

QUESTION_TEXT: dict[str, str] = {
    "behavioral_antiviral_meds": "Has taken antiviral medications",
    "behavioral_avoidance": "Has avoided close contact with people with flu-like symptoms",
    "behavioral_face_mask": "Has bought a face mask",
    "behavioral_wash_hands": "Frequently washes hands or uses hand sanitizer",
    "behavioral_large_gatherings": "Has reduced time at large gatherings",
    "behavioral_outside_home": "Has reduced contact with people outside the household",
    "behavioral_touch_face": "Avoids touching eyes, nose or mouth",
    "doctor_recc_h1n1": "A doctor recommended the H1N1 flu vaccine",
    "doctor_recc_seasonal": "A doctor recommended the seasonal flu vaccine",
    "chronic_med_condition": (
        "Has a chronic medical condition (e.g. asthma, diabetes, heart disease)"
    ),
    "child_under_6_months": "Has regular close contact with a child under six months",
    "health_worker": "Is a healthcare worker",
    "health_insurance": "Has health insurance",
    "h1n1_concern": "Level of concern about the H1N1 flu",
    "h1n1_knowledge": "Level of knowledge about the H1N1 flu",
    "opinion_h1n1_vacc_effective": "Opinion: how effective is the H1N1 vaccine",
    "opinion_h1n1_risk": "Opinion: risk of getting sick with H1N1 flu without the vaccine",
    "opinion_h1n1_sick_from_vacc": "Worry about getting sick from the H1N1 vaccine",
    "opinion_seas_vacc_effective": "Opinion: how effective is the seasonal flu vaccine",
    "opinion_seas_risk": "Opinion: risk of getting sick with seasonal flu without the vaccine",
    "opinion_seas_sick_from_vacc": "Worry about getting sick from the seasonal flu vaccine",
    "household_adults": "Number of other adults in the household (3 = three or more)",
    "household_children": "Number of children in the household (3 = three or more)",
    "age_group": "Age group",
    "education": "Education level",
    "income_poverty": "Household income relative to the poverty threshold",
    "race": "Race / ethnicity",
    "sex": "Sex",
    "marital_status": "Marital status",
    "rent_or_own": "Housing situation",
    "employment_status": "Employment status",
    "census_msa": "Residence within a metropolitan statistical area (MSA)",
    "hhs_geo_region": "Region of residence (anonymised code)",
    "employment_industry": "Industry of employment (anonymised code)",
    "employment_occupation": "Occupation (anonymised code)",
}

VALUE_LABELS: dict[str, dict[int, str]] = {
    "h1n1_concern": {
        0: "Not at all concerned",
        1: "Not very concerned",
        2: "Somewhat concerned",
        3: "Very concerned",
    },
    "h1n1_knowledge": {0: "No knowledge", 1: "A little knowledge", 2: "A lot of knowledge"},
    "opinion_seas_vacc_effective": {
        1: "Not at all effective",
        2: "Not very effective",
        3: "Don't know",
        4: "Somewhat effective",
        5: "Very effective",
    },
    "opinion_seas_risk": {
        1: "Very low",
        2: "Somewhat low",
        3: "Don't know",
        4: "Somewhat high",
        5: "Very high",
    },
    "opinion_seas_sick_from_vacc": {
        1: "Not at all worried",
        2: "Not very worried",
        3: "Don't know",
        4: "Somewhat worried",
        5: "Very worried",
    },
    "household_adults": {0: "0", 1: "1", 2: "2", 3: "3 or more"},
    "household_children": {0: "0", 1: "1", 2: "2", 3: "3 or more"},
}
for _src, _dst in (
    ("opinion_seas_vacc_effective", "opinion_h1n1_vacc_effective"),
    ("opinion_seas_risk", "opinion_h1n1_risk"),
    ("opinion_seas_sick_from_vacc", "opinion_h1n1_sick_from_vacc"),
):
    VALUE_LABELS[_dst] = VALUE_LABELS[_src]

# Labels for the display groups used in explanations (see ml/explain.py).
GROUP_TEXT: dict[str, str] = {
    "protective_behaviors": "Number of protective behaviours reported (0-7)",
    "unanswered_questions": "Number of questions left unanswered",
}


def feature_spec(feature: str) -> dict:
    """Type, allowed values and wording of one questionnaire item.

    ``key_question`` marks the questions a worker should always ask: leaving
    them blank moves the estimate most (see docs/design-decisions.md).
    """
    spec: dict = {
        "name": feature,
        "question": QUESTION_TEXT[feature],
        "key_question": feature in KEY_QUESTIONS,
    }
    if feature in BINARY_FEATURES:
        spec |= {
            "type": "binary",
            "values": [{"value": v, "label": lab} for v, lab in YES_NO.items()],
        }
    elif feature in ORDINAL_NUMERIC_RANGES:
        lo, hi = ORDINAL_NUMERIC_RANGES[feature]
        labels = VALUE_LABELS[feature]
        spec |= {
            "type": "ordinal",
            "values": [{"value": v, "label": labels[v]} for v in range(lo, hi + 1)],
        }
    elif feature in ORDINAL_CATEGORIES:
        spec |= {
            "type": "ordinal_category",
            "values": [{"value": v, "label": v} for v in ORDINAL_CATEGORIES[feature]],
        }
    else:
        spec |= {
            "type": "category",
            "values": [{"value": v, "label": v} for v in NOMINAL_CATEGORIES[feature] or []],
        }
    return spec


def question_label(name: str) -> str:
    """Display text for a question or an explanation group."""
    return QUESTION_TEXT.get(name) or GROUP_TEXT[name]
