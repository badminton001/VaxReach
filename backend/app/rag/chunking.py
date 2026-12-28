"""Split parsed documents into chunks.

Two strategies are implemented so that they can be compared (evals/rag):

``structure``
    Follows the document's own sections. Consecutive small sections under the same
    top-level heading are packed together up to ``target_words``; a section longer
    than that is split at paragraph (then sentence) boundaries, and each
    continuation chunk starts with the last sentences of the previous one
    (``overlap_words``). Every chunk records its heading path, which is embedded
    together with the text so that a passage keeps its context ("Side effects >
    Serious side effects are very rare").

``fixed``
    The baseline: the whole document as one stream of words, cut into windows of
    ``target_words`` with ``overlap_words`` of overlap, ignoring structure.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from app.rag.parsing import ParsedDocument, Section


@dataclass(frozen=True)
class ChunkConfig:
    name: str
    strategy: str  # "structure" or "fixed"
    target_words: int
    overlap_words: int
    heading_context: bool = True  # embed "title | section" together with the text

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


CONFIGS: dict[str, ChunkConfig] = {
    c.name: c
    for c in (
        ChunkConfig("structure-200", "structure", target_words=200, overlap_words=30),
        ChunkConfig("structure-350", "structure", target_words=350, overlap_words=50),
        ChunkConfig(
            "fixed-200", "fixed", target_words=200, overlap_words=30, heading_context=False
        ),
    )
}
DEFAULT_CONFIG = "structure-200"
# Sections shorter than this are merged with a neighbour.
MIN_WORDS = 60
# A list introduction ("... if the person getting the vaccine:") at most this long is
# repeated at the top of a chunk that continues the list.
LEAD_IN_WORDS = 40

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])")


def _wc(text: str) -> int:
    return len(text.split())


def _split_long(paragraph: str, limit: int) -> list[str]:
    """Split a paragraph longer than ``limit`` words at sentence boundaries."""
    if _wc(paragraph) <= limit:
        return [paragraph]
    parts, current = [], []
    for sentence in _SENTENCE.split(paragraph):
        words = sentence.split()
        while len(words) > limit:  # a single enormous "sentence" (tables, lists)
            parts.append(" ".join(words[:limit]))
            words = words[limit:]
        sentence = " ".join(words)
        if current and _wc(" ".join(current)) + len(words) > limit:
            parts.append(" ".join(current))
            current = []
        if sentence:
            current.append(sentence)
    if current:
        parts.append(" ".join(current))
    return parts


def _tail(text: str, words: int) -> str:
    """The last whole sentences of ``text``, at most ``words`` words."""
    if words <= 0:
        return ""
    picked: list[str] = []
    for sentence in reversed(_SENTENCE.split(text)):
        if _wc(" ".join(picked)) + _wc(sentence) > words:
            break
        picked.insert(0, sentence)
    return " ".join(picked)


def _structure_chunks(doc: ParsedDocument, cfg: ChunkConfig) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    buffer: list[str] = []
    label: list[str] = []
    page: int | None = None

    def emit() -> None:
        if buffer:
            out.append({"section": " > ".join(label), "page": page, "text": "\n".join(buffer)})
            buffer.clear()

    def top(section: Section) -> str:
        return section.headings[0] if section.headings else ""

    previous: Section | None = None
    for section in doc.sections:
        size = _wc("\n".join(buffer))
        same_parent = previous is not None and top(previous) == top(section)
        # Sections are packed together when they share a top-level heading, or when
        # one side is too small to stand alone (a one-line section retrieves badly).
        small = size < MIN_WORDS or section.words < MIN_WORDS
        if buffer and not ((same_parent or small) and size + section.words <= cfg.target_words):
            emit()
        if not buffer:
            label, page = section.headings, section.page
        elif section.headings:
            # Packed with the previous section: keep its heading inside the text.
            buffer.append(section.headings[-1] + ":")
            if not same_parent:
                label = []  # spans several top-level sections: no single heading path
        lead_in: str | None = None
        for paragraph in section.paragraphs:
            is_item = paragraph.startswith("- ")
            if not is_item:
                # "Tell your provider if the person getting the vaccine:" introduces the
                # list items that follow it.
                short = paragraph.rstrip().endswith(":") and _wc(paragraph) <= LEAD_IN_WORDS
                lead_in = paragraph if short else None
            for n, piece in enumerate(_split_long(paragraph, cfg.target_words)):
                if buffer and _wc("\n".join(buffer)) + _wc(piece) > cfg.target_words:
                    carry = _tail(buffer[-1], cfg.overlap_words)
                    emit()
                    label, page = section.headings, section.page
                    if is_item and n == 0 and lead_in and lead_in != carry:
                        # A list split between two of its items keeps its introduction,
                        # so that an item is never read without what it is a list of.
                        buffer.append(lead_in)
                    if carry:
                        buffer.append(carry)
                buffer.append(piece)
        previous = section
    emit()
    return out


def _fixed_chunks(doc: ParsedDocument, cfg: ChunkConfig) -> list[dict[str, Any]]:
    words = " ".join(p for s in doc.sections for p in s.paragraphs).split()
    step = cfg.target_words - cfg.overlap_words
    out = []
    for start in range(0, len(words), step):
        window = words[start : start + cfg.target_words]
        if start > 0 and len(window) <= cfg.overlap_words:
            break  # nothing new in this window
        out.append({"section": "", "page": None, "text": " ".join(window)})
    return out


def chunk_document(
    doc: ParsedDocument, entry: dict[str, Any], cfg: ChunkConfig
) -> list[dict[str, Any]]:
    """Chunks of one document, each carrying the metadata needed to cite it."""
    pieces = _structure_chunks(doc, cfg) if cfg.strategy == "structure" else _fixed_chunks(doc, cfg)
    chunks = []
    for i, piece in enumerate(pieces):
        chunks.append(
            {
                "chunk_id": f"{doc.doc_id}#{i:03d}",
                "doc_id": doc.doc_id,
                "title": entry["title"],
                "publisher": entry["publisher"],
                "url": entry["url"],
                "category": entry["category"],
                "barrier_codes": entry.get("barrier_codes", []),
                "section": piece["section"],
                "page": piece["page"],
                "text": piece["text"],
                "words": _wc(piece["text"]),
            }
        )
    return chunks


def embedding_text(chunk: dict[str, Any], cfg: ChunkConfig | None = None) -> str:
    """What is sent to the embedding model for a chunk."""
    if cfg is not None and not cfg.heading_context:
        return chunk["text"]
    head = " | ".join(x for x in (chunk["title"], chunk["section"]) if x)
    return f"{head}\n{chunk['text']}"
