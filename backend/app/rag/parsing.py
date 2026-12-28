"""Turn the raw knowledge-base files (web pages and PDFs) into clean, sectioned text.

Each document becomes a list of ``Section`` objects: a heading path and the
paragraphs under it. The steps, in order:

Web pages
    1. keep only the main content region (``<main>``);
    2. drop scripts, navigation, side bars, "on this page" menus, related-link
       cards, share buttons, footnote markers and screen-reader-only text;
    3. walk headings (h1-h4) to keep the heading hierarchy, and collect
       paragraphs, list items and table rows under the current heading;
    4. drop boilerplate sections (references, related pages, disclaimers).

PDFs
    1. extract text page by page;
    2. remove running headers and footers (lines repeated on many pages) and
       bare page numbers;
    3. re-join words hyphenated across line breaks and lines into paragraphs;
    4. detect headings (short, title-like lines) to recover the section structure.

Both
    Unicode normalisation (NFKC), whitespace collapsing, removal of duplicate
    paragraphs inside a document, and removal of fragments too short to be useful.

Only needed when the knowledge base is built; the running service loads the
finished chunks, so ``bs4`` and ``pypdf`` are imported lazily.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Section:
    headings: list[str]  # heading path, outermost first (without the document title)
    paragraphs: list[str] = field(default_factory=list)
    page: int | None = None  # first PDF page of the section (1-based)

    @property
    def words(self) -> int:
        return sum(len(p.split()) for p in self.paragraphs)


@dataclass
class ParsedDocument:
    doc_id: str
    title: str
    sections: list[Section]
    stats: dict[str, Any]


# --- shared text cleaning -------------------------------------------------------

_TRANSLATE = str.maketrans(
    {
        "­": "",  # soft hyphen
        "​": "",  # zero-width space
        "﻿": "",
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "•": "-",
    }
)


def clean_text(text: str) -> str:
    """NFKC-normalise, unify quotes and dashes, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\bμ (?=g\b)", "μ", text)  # "μ g" in dose tables (NFKC: micro sign -> μ)
    return re.sub(r"\s+([,.;:!?)])", r"\1", text)


# --- HTML -----------------------------------------------------------------------

_DROP_TAGS = [
    "script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg",
    "button", "iframe", "figure", "img", "sup", "select", "input", "label",
]  # fmt: skip
# Class-name fragments of page furniture on cdc.gov, thecommunityguide.org and medicare.gov.
_DROP_CLASS = re.compile(
    r"sr-only|visually-hidden|on-this-page|onthispage|tp-related-pages|related-pages|breadcrumb|"
    r"social-media|share-bar|page-banner|site-title|keep_reading|dfe-block--keep|cdc-references|"
    r"footnote|section-nav|fourth-level-nav|disclaimer-block|other-related-information|"
    r"language-|last-reviewed|content-source|page-meta|page-feedback|"
    r"sticky-top|modal|wm-ipp",
    re.I,
)
# Sections whose content is not knowledge (link lists, citations, legal notes).
_DROP_HEADING = re.compile(
    r"^(on this page|related (pages|topics|information)|references?|resources?|more information|"
    r"for more information|additional (resources|information)|sources?|footnotes?|"
    r"external resources|find a provider|other related information|keep reading|"
    r"content sources?|disclaimer|promotional materials|rationale statement|"
    r"supporting materials|considerations for implementation and resources|"
    r"implementation considerations and resources|what's on this page)\b",
    re.I,
)
_BOILERPLATE = re.compile(
    r"^(print|minus|related pages|español|spanish|view all|back to top|skip to|"
    r"last reviewed|page last|content source|sources?:?|learn more|read more|"
    r"keep reading:?|download|see also:?|at a glance|key points|what to know)\W*$",
    re.I,
)


def _keep_class(el: Any) -> bool:
    return not _DROP_CLASS.search(" ".join(el.get("class") or []))


def parse_html(doc_id: str, title: str, raw: bytes) -> ParsedDocument:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(raw.decode("utf-8", errors="replace"), "html.parser")
    main = soup.find("main") or soup.find("article") or soup.body or soup
    raw_words = len(main.get_text(" ", strip=True).split())

    for el in main.find_all(_DROP_TAGS):
        el.decompose()
    for el in main.find_all(True):
        if el.attrs is not None and not _keep_class(el):
            el.decompose()

    # Call-out boxes are asides, not sections: a box that only links elsewhere is
    # dropped, and the title of any other box becomes the first words of its text,
    # so that it does not interrupt the section it sits in.
    for box in main.select(".cdc-callout"):
        head = box.find(["h2", "h3", "h4", "h5"])
        label = clean_text(head.get_text(" ", strip=True)) if head else ""
        body_words = len(box.get_text(" ", strip=True).split()) - len(label.split())
        if body_words < 20 or _DROP_HEADING.match(label) or _BOILERPLATE.match(label):
            box.decompose()
        elif head is not None:
            first = box.find("p")
            if first is not None:
                first.insert(0, label.rstrip(":.") + ": ")
                head.decompose()
            else:
                head.name = "p"
                head.string = label.rstrip(":.") + ":"

    heading_texts = {
        clean_text(h.get_text(" ", strip=True)).lower().rstrip(":")
        for h in main.find_all(["h2", "h3", "h4"])
    }
    sections: list[Section] = [Section(headings=[])]
    path: dict[int, str] = {}
    skipping = False
    skip_level = 0
    block_tags = ["h1", "h2", "h3", "h4", "p", "li", "tr", "dt", "dd", "blockquote"]
    for el in main.find_all(block_tags):
        if el.name in ("p", "li", "dd", "blockquote") and el.find(["p", "li", "tr"]):
            # A container: its children are visited on their own. Keep only the text
            # that belongs to the container itself (e.g. the lead-in of a nested list).
            own = [c for c in el.children if getattr(c, "name", None) not in ("ul", "ol", "table")]
            if any(getattr(c, "name", None) == "p" for c in own):
                continue
            text = clean_text(" ".join(c.get_text(" ", strip=True) for c in own))
        elif el.name == "tr":
            cells = [clean_text(c.get_text(" ", strip=True)) for c in el.find_all(["th", "td"])]
            text = " | ".join(c for c in cells if c)
        else:
            text = clean_text(el.get_text(" ", strip=True))
        if not text:
            continue
        if el.name[0] == "h" and el.name[1:].isdigit():
            level = int(el.name[1])
            if level == 1:
                continue  # the page title; kept as document metadata
            if skipping and level > skip_level:
                continue
            skipping = bool(_DROP_HEADING.match(text))
            skip_level = level
            if skipping:
                continue
            path = {k: v for k, v in path.items() if k < level}
            path[level] = text.rstrip(":")
            sections.append(Section(headings=[path[k] for k in sorted(path)]))
            continue
        if skipping or _BOILERPLATE.match(text):
            continue
        if el.name == "li" and text.lower().rstrip(":") in heading_texts:
            continue  # in-page tab or jump navigation repeating a heading
        if el.name in ("li", "dd"):
            text = "- " + text
        sections[-1].paragraphs.append(text)

    return _finish(doc_id, title, sections, raw_words, pages=None)


# --- PDF ------------------------------------------------------------------------

_PAGE_NUMBER = re.compile(r"^(page\s+)?\d{1,3}(\s+of\s+\d{1,3})?$", re.I)
# Text extraction splits words at the "fi" / "fl" ligatures of some PDFs ("specifi c",
# "infl uence", "fi rst"); no English word ends in "fi" or "fl", so the space is removed.
_LIGATURE_SPLIT = re.compile(r"\b([A-Za-z]*f[il]) (?=[a-z])")
# Journal masthead lines ("U.S. Department of Health and Human Services | ... | MMWR | ...").
_MASTHEAD = re.compile(r"\|\s*MMWR\s*\|")
_BULLET = re.compile(r"^([-*•▪●o]|\d{1,2}[.)])\s+")
_SENTENCE_END = re.compile(r"[.!?:;\"')\]]$")


def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().lower())


def _is_heading(line: str, next_line: str | None) -> bool:
    words = line.split()
    if len(words) <= 4 and _DROP_HEADING.match(line):
        return True  # "References", "Disclaimer": always a section boundary
    if not 1 <= len(words) <= 12 or len(line) > 90:
        return False
    if _SENTENCE_END.search(line) and not line.endswith(")") or line.endswith(","):
        return False
    if _BULLET.match(line) or not line[0].isalpha() or not line[0].isupper():
        return False
    if re.search(r"\d{4}|et al|\bdoi\b|https?:|@|\|", line):
        return False
    content = [w for w in words if len(w) > 3]
    capitalised = sum(w[0].isupper() for w in content)
    title_like = line.isupper() or (content and capitalised / len(content) >= 0.6)
    # A heading is followed by body text that starts a new sentence.
    follows = next_line is not None and next_line[:1].isupper() and len(next_line.split()) >= 4
    return bool(title_like and follows) or (line.isupper() and len(words) >= 2)


def _normalise_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", line).translate(_TRANSLATE)
    line = re.sub(r"[ \t]+", " ", line).strip()
    return "" if _MASTHEAD.search(line) else line


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


_SECTION_NUMBER = re.compile(r"^\d{1,2}\.\s+")
# Marks a paragraph boundary measured from line positions (two-column pages); a plain
# empty line only ends a paragraph when the sentence before it is complete.
PARAGRAPH_GAP = "\x00"


def _column_lines(page: Any, layout: dict[str, Any]) -> tuple[list[str], set[int], int]:
    """Lines of a two-column page in reading order: the whole left column, then the
    whole right column.

    ``pypdf``'s plain extraction reads such a page line by line across both columns,
    interleaving them. Here every text run is placed by its coordinates instead, and
    only runs in the fonts the manifest names for body text, list bullets and section
    headings are kept: the title block, the language note and the footer
    ("OFFICE USE ONLY", the statute number, the edition date) are set in other fonts.

    Returns the lines (``""`` marks a paragraph gap), the indexes of heading lines and
    the number of words before any filtering.
    """
    text_fonts = layout.get("text_fonts", [])
    heading_fonts = layout.get("heading_fonts", [])
    bullet_fonts = layout.get("bullet_fonts", [])
    middle = float(page.mediabox.width) / 2
    runs: list[tuple[int, float, float, str, str]] = []  # column, y, x, kind, text
    raw: list[str] = []

    def visit(text: str, cm: list[float], tm: list[float], font: Any, size: float) -> None:
        text = text.replace("\n", " ")
        if not text.strip():
            return
        raw.append(text)
        name = str((font or {}).get("/BaseFont", ""))
        if any(f in name for f in bullet_fonts):
            kind, text = "text", "• "
        elif any(f in name for f in heading_fonts):
            kind = "heading"
        elif any(f in name for f in text_fonts):
            kind = "text"
        else:
            return  # page furniture
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        runs.append((0 if x < middle else 1, y, x, kind, text))

    page.extract_text(visitor_text=visit)
    runs.sort(key=lambda r: (r[0], -r[1], r[2]))

    # Runs on the same baseline of the same column form one line.
    rows: list[dict[str, Any]] = []
    for column, y, _x, kind, text in runs:
        row = rows[-1] if rows else None
        if row and row["column"] == column and abs(row["y"] - y) < 2:
            row["text"] += text
            row["heading"] = row["heading"] and kind == "heading"
        else:
            rows.append({"column": column, "y": y, "text": text, "heading": kind == "heading"})

    # A vertical gap clearly wider than the usual line spacing separates paragraphs.
    gaps = sorted(
        a["y"] - b["y"] for a, b in zip(rows, rows[1:], strict=False) if a["column"] == b["column"]
    )
    spacing = gaps[len(gaps) // 2] if gaps else 0.0
    lines: list[str] = []
    headings: set[int] = set()
    previous: dict[str, Any] | None = None
    for row in rows:
        text = _normalise_line(row["text"])
        if not text:
            continue
        same_column = previous is not None and previous["column"] == row["column"]
        if row["heading"] and previous is not None and previous["heading"] and same_column:
            lines[-1] = f"{lines[-1]} {text}"  # a heading wrapped onto a second line
        else:
            if lines and same_column and previous["y"] - row["y"] > 1.3 * spacing:
                lines.append(PARAGRAPH_GAP)  # measured, so it always ends the paragraph
            elif lines and not same_column:
                lines.append("")  # column or page break: the sentence may continue
            if row["heading"]:
                headings.add(len(lines))
            lines.append(text)
        previous = row
    for i in headings:
        lines[i] = _SECTION_NUMBER.sub("", lines[i])  # "3. Talk with ..." -> "Talk with ..."
    return lines, headings, sum(len(t.split()) for t in raw)


def parse_pdf(
    doc_id: str,
    title: str,
    path: Path,
    pages: list[list[int]] | None = None,
    layout: dict[str, Any] | None = None,
) -> ParsedDocument:
    """``pages`` lists inclusive 1-based page ranges to keep (default: all pages).

    ``layout`` (from the manifest) describes a two-column document:
    ``{"columns": 2, "text_fonts": [...], "heading_fonts": [...], "bullet_fonts": [...]}``,
    font names matched as substrings of the PDF's base font names. Such pages are read
    column by column (``_column_lines``) and their headings come from the heading font
    rather than from the line-shape heuristic.
    """
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(str(path))
    ranges = pages or [[1, len(reader.pages)]]
    numbers = [n for a, b in ranges for n in range(a, min(b, len(reader.pages)) + 1)]
    first = numbers[0]
    two_column = bool(layout) and layout.get("columns") == 2
    page_lines: list[tuple[int, list[str], set[int] | None]] = []
    raw_words = 0
    for number in numbers:
        page = reader.pages[number - 1]
        if two_column:
            lines, font_heads, words = _column_lines(page, layout)
            page_lines.append((number, lines, font_heads))
            raw_words += words
        else:
            text = page.extract_text() or ""
            lines = [_normalise_line(ln) for ln in text.split("\n")]
            page_lines.append((number, lines, None))
            raw_words += sum(len(ln.split()) for ln in lines)

    # Running headers/footers: the same line (digits ignored) near the top or bottom
    # of several pages (two in a short document, three otherwise). Two-column pages
    # have already lost theirs through the font filter.
    edge = Counter()
    for _, lines, font_heads in page_lines:
        if font_heads is not None:
            continue
        non_empty = [ln for ln in lines if ln]
        for ln in {_line_key(x) for x in non_empty[:3] + non_empty[-3:]}:
            edge[ln] += 1
    limit = 2 if len(page_lines) <= 6 else 3
    furniture = {k for k, n in edge.items() if n >= limit and len(k) < 120}

    sections: list[Section] = [Section(headings=[], page=first)]
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            text = _LIGATURE_SPLIT.sub(r"\1", clean_text(" ".join(buffer)))
            sections[-1].paragraphs.append(text)
            buffer.clear()

    for number, lines, font_heads in page_lines:
        if font_heads is None:
            lines = [
                ln
                for ln in lines
                if not (ln and (_line_key(ln) in furniture or _PAGE_NUMBER.match(ln)))
            ]
        for i, line in enumerate(lines):
            if font_heads is not None and i in font_heads:
                # Known from its font: every heading starts a top-level section.
                flush()
                sections.append(Section(headings=[line.rstrip(":")], page=number))
                continue
            if line == PARAGRAPH_GAP:
                flush()
                continue
            if not line:
                # A blank line ends a paragraph unless the sentence clearly continues.
                if buffer and _SENTENCE_END.search(buffer[-1]):
                    flush()
                continue
            nxt = next((x for x in lines[i + 1 :] if x and x != PARAGRAPH_GAP), None)
            if font_heads is None and (not buffer or _SENTENCE_END.search(buffer[-1])):
                if _is_heading(line, nxt):
                    flush()
                    # Consecutive heading lines (title + subtitle) nest one level deep.
                    previous = sections[-1]
                    if not previous.paragraphs and previous.headings:
                        heads = previous.headings[:1] + [line.rstrip(":")]
                        sections[-1] = Section(headings=heads, page=previous.page)
                    else:
                        sections.append(Section(headings=[line.rstrip(":")], page=number))
                    continue
            if _BULLET.match(line):
                flush()
                line = "- " + _BULLET.sub("", line)
            if buffer and buffer[-1].endswith("-") and line[:1].islower():
                buffer[-1] = buffer[-1][:-1] + line  # re-join a hyphenated word
            else:
                buffer.append(line)
            if _SENTENCE_END.search(line) and nxt is not None and _BULLET.match(nxt):
                flush()
        # A page break does not end a paragraph: the sentence may continue overleaf.
    flush()

    kept: list[Section] = []
    skipping = False
    for sec in sections:
        head = sec.headings[-1] if sec.headings else ""
        if head and _DROP_HEADING.match(head):
            skipping = True
            continue
        if head:
            skipping = False
        if not skipping:
            kept.append(sec)
    # The document title printed above the first heading repeats the manifest title
    # (the MMWR title spans three lines) and would become a passage of its own.
    title_key = _plain(title)
    if kept and not kept[0].headings:
        kept[0].paragraphs = [
            p for p in kept[0].paragraphs if len(_plain(p)) < 20 or _plain(p) not in title_key
        ]
    return _finish(doc_id, title, kept, raw_words, pages=len(page_lines))


# --- shared finishing -----------------------------------------------------------


def _finish(
    doc_id: str, title: str, sections: list[Section], raw_words: int, pages: int | None
) -> ParsedDocument:
    seen: set[str] = set()
    duplicates = 0
    out: list[Section] = []
    for sec in sections:
        paragraphs = []
        for p in sec.paragraphs:
            key = re.sub(r"\W+", "", p.lower())
            if len(key) < 12 and len(p.split()) < 3 and not p.startswith("- "):
                continue  # stray fragment (short list items such as symptoms are kept)
            if key in seen and len(p.split()) >= 6:
                duplicates += 1
                continue
            seen.add(key)
            paragraphs.append(p)
        if paragraphs:
            out.append(Section(headings=sec.headings, paragraphs=paragraphs, page=sec.page))
    stats = {
        "raw_words": raw_words,
        "clean_words": sum(s.words for s in out),
        "sections": len(out),
        "duplicate_paragraphs_removed": duplicates,
    }
    if pages is not None:
        stats["pages"] = pages
    return ParsedDocument(doc_id=doc_id, title=title, sections=out, stats=stats)


def parse_document(entry: dict[str, Any], kb_dir: Path) -> ParsedDocument:
    """Parse one manifest entry (``format`` is ``html`` or ``pdf``)."""
    path = kb_dir / entry["file"]
    if entry["format"] == "pdf":
        return parse_pdf(
            entry["doc_id"], entry["title"], path, entry.get("pages"), entry.get("layout")
        )
    return parse_html(entry["doc_id"], entry["title"], path.read_bytes())
