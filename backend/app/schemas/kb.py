"""Request and response models of the knowledge-base endpoints (/qa, /kb/search, /kb/documents).

The allowed filter values are read from the barrier vocabulary
(``ml/artifacts/barrier_codes.json``) and the document registry
(``kb/manifest.json``), so an unknown value is rejected with 422.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import REPO_ROOT
from ml.barriers import barrier_codes

BARRIER_CODES = tuple(barrier_codes())
CATEGORIES = tuple(
    json.loads((REPO_ROOT / "kb" / "manifest.json").read_text(encoding="utf-8"))["categories"]
)

BarrierCode = Literal[BARRIER_CODES]  # type: ignore[valid-type]
Category = Literal[CATEGORIES]  # type: ignore[valid-type]


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    barrier_codes: list[BarrierCode] | None = Field(  # type: ignore[valid-type]
        None,
        description="Only documents tagged as addressing at least one of these barriers.",
        max_length=6,
    )
    categories: list[Category] | None = Field(  # type: ignore[valid-type]
        None,
        description="Only documents of these categories: vaccine_facts, communication, "
        "interventions.",
        max_length=3,
    )


class QARequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question": "Can the flu shot give you the flu?",
                "top_k": 5,
                "filters": {"barrier_codes": ["fears_side_effects"]},
            }
        },
    )

    question: str = Field(..., min_length=3, max_length=1000, description="The question.")
    top_k: int = Field(5, ge=1, le=10, description="Number of passages to retrieve.")
    filters: SearchFilters | None = None


class SearchRequest(QARequest):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question": "free or low-cost flu vaccine and where to get vaccinated",
                "top_k": 5,
                "filters": {"barrier_codes": ["access_barrier"]},
            }
        },
    )

    method: Literal["auto", "hybrid", "vector", "keyword"] = Field(
        "auto",
        description="`auto` (default) is vector search, or keyword search when the embedding "
        "provider cannot be used. `hybrid` merges vector and keyword results. `vector` and "
        "`hybrid` need the embedding API key.",
    )


class Citation(BaseModel):
    n: int = Field(..., description="The number used in the answer, e.g. 1 for [1].")
    doc_id: str
    title: str
    publisher: str
    url: str
    chunk_id: str = Field(..., description="The passage, as stored in the knowledge base.")
    section: str | None = Field(None, description="Heading path of the passage in its document.")
    category: str
    snippet: str = Field(..., description="The beginning of the passage.")
    score: float | None = Field(
        None, description="Cosine similarity of question and passage; null if found by keywords."
    )


class RetrievalInfo(BaseModel):
    method: str = Field(..., description="vector, hybrid or keyword.")
    top_k: int
    passages: int = Field(..., description="Number of passages given to the language model.")


class QAResponse(BaseModel):
    answer: str
    citations: list[Citation]
    grounded: bool = Field(
        ...,
        description="True when every citation in the answer refers to a retrieved passage "
        "(invalid citation numbers are removed and make this false).",
    )
    abstained: bool = Field(
        ..., description="True when the sources do not support an answer; nothing is invented."
    )
    abstain_reason: str | None = Field(
        None,
        description="no_passages, low_similarity (nothing relevant was retrieved), "
        "model_abstained (the passages do not contain the answer) or no_valid_citation.",
    )
    retrieval: RetrievalInfo

    model_config = {
        "json_schema_extra": {
            "example": {
                "answer": "No. Flu shots are made with inactivated (killed) virus or a single "
                "protein, so they cannot cause flu illness [1]. Mild soreness, headache or "
                "low-grade fever can occur and usually pass quickly [2].",
                "citations": [
                    {
                        "n": 1,
                        "doc_id": "cdc-flu-misconceptions",
                        "title": "Misconceptions About Seasonal Flu and Flu Vaccines",
                        "publisher": "CDC",
                        "url": "https://www.cdc.gov/flu/vaccines/misconceptions.html",
                        "chunk_id": "cdc-flu-misconceptions#000",
                        "section": None,
                        "category": "communication",
                        "snippet": "Getting a flu vaccine will not give you flu ...",
                        "score": 0.4975,
                    }
                ],
                "grounded": True,
                "abstained": False,
                "abstain_reason": None,
                "retrieval": {"method": "vector", "top_k": 5, "passages": 5},
            }
        }
    }


class Passage(BaseModel):
    rank: int
    doc_id: str
    title: str
    publisher: str
    url: str
    chunk_id: str
    section: str | None
    category: str
    page: int | None = Field(None, description="First PDF page of the passage's section.")
    text: str
    score: float | None = Field(
        None, description="Cosine similarity with the question; null if found by keywords only."
    )
    found_by: list[str] = Field(..., description="Which searches returned it: vector, keyword.")


class SearchResponse(BaseModel):
    question: str
    method: str = Field(..., description="The search actually used: vector, hybrid or keyword.")
    passages: list[Passage]


class KBDocument(BaseModel):
    doc_id: str
    title: str
    publisher: str
    url: str
    category: str
    license: str
    format: str
    retrieved: str | None
    barrier_codes: list[str]
    chunks: int


class DocumentsResponse(BaseModel):
    count: int
    categories: dict[str, str]
    documents: list[KBDocument]
    knowledge_base: dict[str, Any] = Field(..., description="Current state, as in /health.")
