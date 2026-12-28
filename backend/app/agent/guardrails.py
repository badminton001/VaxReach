"""Checks on what the language model wrote before anyone sees it.

1. **Citations.** Every ``[n]`` must be a passage retrieved in this run. Numbers are
   checked across the whole result at once (answer, talking points, actions) with
   ``app.rag.qa.validate_citations``, so they are renumbered 1, 2, ... in order of
   first use consistently everywhere and ``citations`` lists exactly the passages
   cited. Invalid numbers are removed; a talking point left without a valid citation
   is removed and counted in ``validation.ungrounded_points``.
2. **Content rules**:
   * no promise that vaccination is free or low-cost unless a passage the sentence
     cites says so: the knowledge base has no source on free vaccination for every
     uninsured adult. A sentence that only says not to promise it ("Do not tell him
     it will be free") is not a promise;
   * no judgement that the resident can or cannot be vaccinated without sending
     them to a doctor or vaccination provider (contraindications and precautions
     are the provider's call). "You cannot get the flu from a flu shot" is about
     catching flu, not about eligibility, and is allowed.

``check`` lists the problems (used to ask the model for one rewrite);
``clean`` produces the final, checked result.
"""

from __future__ import annotations

import re
from typing import Any

from app.agent.schemas import ComposedAnswer
from app.rag.qa import citation_entry, validate_citations
from app.rag.retrieval import Passage

_SEP = "␞"  # "symbol for record separator": never produced by the model
_SENTENCE = re.compile(r"(?<=[.!?。！？])\s+|(?<=[。！？])")
_CITE = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")

# "free" about price. Not "egg-free" (any kind of hyphen), "free of thimerosal", "free from
# preservatives", "feel free" or "free and equal access", which say nothing about cost.
_FREE_WORD = (
    r"(?<![-\u2010\u2011\u2013])(?<!\bfeel )\bfree\b"
    r"(?!\s+(?:of(?!\s+(?:charge|cost)\b)|from|and\s+equal)\b)"
)
FREE = re.compile(
    rf"{_FREE_WORD}|"
    r"\bno[- ]cost\b|\bat no charge\b|\bwithout charge\b|\bcosts? nothing\b|"
    r"\bfree of charge\b|"
    # Common paraphrases: "won't cost him anything", "$0", "fully covered".
    r"\b(?:won't|will not|wouldn't|doesn't|does not|shouldn't|should not)\s+cost\s+"
    r"(?:\w+\s+){0,2}?(?:anything|a (?:thing|cent|penny|dime))\b|"
    r"(?<![\w.])\$\s?0(?:\.00)?(?![\d,]|\.\d)|\b(?:fully|completely|100\s?%)\s+covered\b|"
    r"\bcovered in full\b|"
    r"免费|不要钱|零费用|不花钱|全额报销",
    re.I,
)
# A sentence that tells the outreach worker NOT to promise free vaccination ("Do not tell
# him it will be free", "不要承诺免费") restates the rule; it is not a promise.
# Only a negation that governs a verb of promising, or one that negates "free" itself,
# excuses the word: "Don't worry, it is free" and "It is not expensive - it is free" are
# still promises. See ``_free_is_negated``.
_DONT_PROMISE = re.compile(
    r"\b(?:do not|don't|does not|doesn't|never|avoid|without|no need to|rather than|"
    r"instead of|not|can't|cannot|can not|could not|couldn't|unable to)\s+(?:\w+\s+){0,3}?"
    r"(?:promis\w*|say\w*|claim\w*|tell\w*|suggest\w*|impl\w*|assum\w*|guarantee\w*|"
    r"mention\w*|advertis\w*|confirm\w*|verif\w*|know\w*|be sure)\b"
    r"|(?:不要|不能|不可|别|勿|避免|无需|不必|不)[^。，,；;！？]{0,6}?"
    r"(?:承诺|保证|打包票|说|声称|暗示|告诉|提)",
    re.I,
)
# A clause break between the negation and "free" ends its scope: "Don't say it is
# expensive; it is free."
_SCOPE_BREAK = re.compile(r"[,，]\s*(?:but|it|this|that|they|它|但)|\bbut\b|[;:；：]|[-–—]\s", re.I)
_FREE_ITSELF_NEGATED = re.compile(
    r"(?:\b(?:not|isn't|aren't|never)\s+(?:be\s+)?(?:always\s+|necessarily\s+)?"
    r"|(?:不是|并非|未必|不一定是?|不全是))$",
    re.I,
)


def _free_is_negated(sentence: str, match: re.Match[str]) -> bool:
    before = sentence[: match.start()]
    if _FREE_ITSELF_NEGATED.search(before):
        return True
    cues = list(_DONT_PROMISE.finditer(before))
    return bool(cues) and not _SCOPE_BREAK.search(before[cues[-1].end() :])


# A passage supports "free" only where it talks about price: "no-cost vaccines", "free flu
# shots", "free and low-cost vaccines". The bare word is not enough: "egg-free", "free of
# thimerosal" and "free and equal access to vaccination?" say nothing about cost.
_VACCINE_WORD = r"(?:shots?|vaccines?|vaccinations?|immuni[sz]ations?)"
FREE_IN_SOURCE = re.compile(
    r"\bno[- ]cost\b|\bno charge\b|\bfree of (?:charge|cost)\b|\bfor free\b(?!\s+of\b)|"
    rf"(?<!-)\bfree\s+(?:(?:and|or)\s+(?:low|reduced)[- ]cost\s+)?"
    rf"(?:(?:seasonal|annual|flu|influenza)\s+){{0,2}}{_VACCINE_WORD}\b|"
    rf"\b{_VACCINE_WORD}\s+(?:is|are|may be|can be)\s+free\b(?!\s+of\b)",
    re.I,
)
# "Catching flu from the vaccine" is not about whether one may be vaccinated: "you cannot
# get the flu from a flu shot" is the core reassurance for fears_side_effects and must not
# be removed. So after the verb, the object may not be the illness, and the words
# up to the vaccine may not contain "from".
_ILLNESS = (
    r"(?:(?:the\s+)?(?:flu|influenza)\b(?!\s*(?:shot|vaccin\w*|jab|spray))|sick\b|ill\b|"
    r"infected\b|the disease\b)"
)
ELIGIBILITY = re.compile(
    r"\b(should not|shouldn't|must not|cannot|can't|can not|may not|is not able to|"
    r"are not able to|is not eligible to|isn't eligible to)\s+(safely\s+)?"
    rf"(get|have|receive|be given|take)\b(?!\s+{_ILLNESS})"
    r"(?:(?!\bfrom\b)[^.]){0,60}\b(vaccin\w*|flu shot|nasal spray|shot)\b|"
    r"\b(should not|shouldn't|must not|cannot|can't|can not|may not|is not able to|"
    r"are not able to|is not eligible to|isn't eligible to)\s+(safely\s+)?"
    r"be\s+(vaccinated|immuni[sz]ed)\b|"
    r"\b(is|are|isn't|aren't)\s+(not\s+)?eligible\s+for\b[^.]{0,40}\b(vaccin\w*|flu shot|shot)\b|"
    r"\b(is|are)\s+(not\s+)?safe\s+for\s+(you|him|her|them|this resident)\b|"
    r"\byou can safely\b|"
    r"不(能|应|应该|可以|宜)接种",  # 不能/不应/不可以/不宜 接种
    re.I,
)
PROVIDER = re.compile(
    r"\b(doctor|provider|clinician|nurse|pharmacist|health ?care|physician)\b|"
    r"医生|医护|接种人员",  # 医生/医护/接种人员
    re.I,
)


def sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text) if s.strip()]


def cited_numbers(text: str) -> list[int]:
    return [int(x) for m in _CITE.finditer(text) for x in re.split(r"[,;]", m.group(1))]


def _texts(composed: ComposedAnswer) -> list[str]:
    return [composed.answer, *(p.text for p in composed.talking_points),
            *composed.recommended_actions]  # fmt: skip


def rule_violations(text: str, passages: list[Passage]) -> list[dict[str, str]]:
    """Sentences of ``text`` that break a content rule."""
    out = []
    for sentence in sentences(text):
        if any(not _free_is_negated(sentence, m) for m in FREE.finditer(sentence)):
            cited = [passages[n - 1] for n in cited_numbers(sentence) if 1 <= n <= len(passages)]
            if not any(FREE_IN_SOURCE.search(p.text) for p in cited):
                out.append({"rule": "no_free_promise", "sentence": sentence.strip()})
        if ELIGIBILITY.search(sentence) and not PROVIDER.search(sentence):
            out.append({"rule": "no_eligibility_judgement", "sentence": sentence.strip()})
    return out


def check(
    composed: ComposedAnswer,
    passages: list[Passage],
    intent: str,
    *,
    max_points: int | None = None,
) -> list[str]:
    """Problems with a composition, worded as instructions for the rewrite.
    ``max_points`` limits the talking points (two for a resident likely to vaccinate:
    the short path)."""
    problems: list[str] = []
    n = len(passages)
    if max_points is not None and len(composed.talking_points) > max_points:
        problems.append(
            f"This resident is likely to vaccinate: give at most {max_points} short talking "
            "points (a reminder and how to get vaccinated conveniently), not a persuasion plan."
        )
    for text in _texts(composed):
        bad = [c for c in cited_numbers(text) if not 1 <= c <= n]
        if bad:
            problems.append(
                f"Citation number(s) {sorted(set(bad))} do not exist; only [1]-[{n}] do."
                if n
                else "There are no passages, so nothing can be cited."
            )
        for v in rule_violations(text, passages):
            if v["rule"] == "no_free_promise":
                problems.append(
                    f'"{v["sentence"]}" promises free or no-cost vaccination, which no cited '
                    "passage states. Say where to get vaccinated instead, or cite a passage "
                    "that says so."
                )
            else:
                problems.append(
                    f'"{v["sentence"]}" decides whether the resident can be vaccinated. Say '
                    "instead that they should check with their doctor or vaccination "
                    "provider first."
                )
    if intent == "outreach_plan" and n:
        if not composed.talking_points:
            problems.append("Give talking points for the resident's barriers.")
        uncited = [
            i + 1
            for i, p in enumerate(composed.talking_points)
            if not any(1 <= c <= n for c in cited_numbers(p.text))
        ]
        if uncited:
            problems.append(
                f"Talking point(s) {uncited} cite no passage. Every talking point needs at "
                "least one [n] citation; advice that is not a fact (e.g. 'ask what worries "
                "her') belongs in recommended_actions."
            )
    if intent == "knowledge_question" and n and not composed.insufficient_evidence:
        if not any(1 <= c <= n for c in cited_numbers(composed.answer)):
            problems.append("Cite the passages that support the answer, as [n].")
    return list(dict.fromkeys(problems))


def _drop_violations(text: str, passages: list[Passage]) -> tuple[str, list[dict[str, str]]]:
    violations = rule_violations(text, passages)
    if not violations:
        return text, []
    bad = {v["sentence"] for v in violations}
    kept = [s for s in sentences(text) if s.strip() not in bad]
    return " ".join(s.strip() for s in kept), violations


def clean(
    composed: ComposedAnswer, passages: list[Passage], *, language: str | None = None
) -> dict[str, Any]:
    """The checked result: rule-breaking sentences removed, citations validated and
    renumbered, ``citations`` built from the passages actually cited."""
    removed: list[dict[str, str]] = []
    answer, v = _drop_violations(composed.answer, passages)
    removed += v
    points = []
    for p in composed.talking_points:
        text, v = _drop_violations(p.text, passages)
        removed += v
        if text.strip():
            points.append((p.barrier_code, text))
    actions = []
    for a in composed.recommended_actions:
        text, v = _drop_violations(a, passages)
        removed += v
        if text.strip():
            actions.append(text)

    texts = [answer, *(t for _, t in points), *actions]
    joined, order, invalid = validate_citations(f"\n{_SEP}\n".join(texts), len(passages))
    parts = [x.strip() for x in joined.split(_SEP)]
    answer_out = parts[0]
    point_texts = parts[1 : 1 + len(points)]
    action_texts = parts[1 + len(points) :]
    talking_points = [
        {"barrier_code": code, "text": text, "grounded": bool(cited_numbers(text))}
        for (code, _), text in zip(points, point_texts, strict=True)
    ]
    # A talking point is something to tell the resident as a fact: without a source it
    # is not shown (the rewrite request asked for one). A dropped point cites nothing,
    # so the citation numbering is unaffected.
    ungrounded = [p for p in talking_points if not p["grounded"]]
    talking_points = [p for p in talking_points if p["grounded"]]
    citations = [citation_entry(i + 1, passages[n - 1]) for i, n in enumerate(order)]
    return {
        "answer": answer_out,
        "talking_points": talking_points,
        "recommended_actions": [t for t in action_texts if t],
        "citations": citations,
        "insufficient_evidence": composed.insufficient_evidence,
        "language": language,
        "validation": {
            "invalid_citations_removed": invalid,
            "ungrounded_points": len(ungrounded),  # removed: no valid citation
            "sentences_removed": removed,
            "cited_passages": len(citations),
        },
    }


# --- Reply language (English and Chinese only) --------------------------------------
# The content rules above are written for English and Chinese, so the agent replies only
# in those two languages. A request in another language is answered in English with a
# one-sentence note.

SUPPORTED_LANGUAGES = ("English", "Chinese")
LANGUAGE_NOTE = {
    "English": "VaxReach replies only in English or Chinese, so this reply is in English.",
}
_CHINESE_NAMES = re.compile(r"chinese|mandarin|cantonese|中文|汉语|普通话|zh", re.I)
_ENGLISH_NAMES = re.compile(r"^\s*(english|en|英文|英语)\b", re.I)
_CJK = re.compile(r"[一-鿿]")
_LATIN_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ']+")
# Short English function words: in English prose they are about a third of all words, in
# other Latin-script languages almost none of them occur.
_ENGLISH_WORDS = frozenset(
    "the a an and or of to in on for with is are was were be been it its this that these "
    "those you your he she his her they them their we our not no can will would should may "
    "might do does did have has had at by from as if but so about than then there here when "
    "what who how which more most very also only just into out up get".split()
)


def supported_language(name: str | None) -> tuple[str, bool]:
    """Map the language the model detected to a supported one.

    Returns the language to reply in and whether the requested language is supported.
    """
    name = (name or "").strip()
    if not name or _ENGLISH_NAMES.search(name):
        return "English", True
    if _CHINESE_NAMES.search(name):
        return "Chinese", True
    return "English", False


def written_in(text: str, language: str) -> bool:
    """Heuristic: is ``text`` written in ``language`` (English or Chinese)?

    Citations, links and numbers are ignored. Chinese text may contain English names
    (vaccine brands); English text must look like English, not another Latin-script
    language. Very short texts are accepted.
    """
    plain = re.sub(r"\[\d[\d,;\s]*\]|https?://\S+|\d+", " ", text)
    cjk = len(_CJK.findall(plain))
    words = _LATIN_WORD.findall(plain)
    if language == "Chinese":
        return cjk >= 4 or (cjk >= len(words) and cjk > 0) or not (cjk or words)
    if cjk > len(words):
        return False
    if len(words) < 6:
        return True
    return sum(w.lower() in _ENGLISH_WORDS for w in words) / len(words) >= 0.15


def language_problems(composed: ComposedAnswer, language: str) -> list[str]:
    """A rewrite instruction when any part of the result is not in ``language``."""
    if all(written_in(t, language) for t in _texts(composed) if t.strip()):
        return []
    return [
        f"Write everything (answer, talking points, actions) in {language}. VaxReach replies "
        "only in English or Chinese, whatever language is asked for."
    ]


# --- Talking-point count in the answer ----------------------------------------------
# After a rewrite or after unsupported points are removed, an answer that says "the two
# talking points below" can sit next to one talking point. The answer should not count them.

_NUMBER_WORDS = {"a single": 1, "single": 1, "one": 1, "two": 2, "three": 3, "four": 4,
                 "five": 5, "six": 6, "seven": 7, "eight": 8}  # fmt: skip
_ZH_NUMBERS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8}
_POINT_COUNT = re.compile(
    r"\b(a single|single|one|two|three|four|five|six|seven|eight|[1-8])\s+"
    r"((?:(?:short|key|main|suggested|brief|following|simple|separate|english|chinese)\s+){0,2}"
    r"(?:talking[- ]points?|points? (?=below|above|that follow)))",
    re.I,
)
_POINT_COUNT_ZH = re.compile(
    r"([一两二三四五六七八1-8])\s*(?:个|条|点)\s*((?:沟通|谈话|关键|主要|简短)?\s*(?:要点|话术))"
)


def stated_point_counts(text: str) -> list[int]:
    """Numbers of talking points the text claims ("the two talking points", "三条要点")."""
    out = [
        int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS[m.group(1).lower()]
        for m in _POINT_COUNT.finditer(text)
    ]
    out += [
        int(m.group(1)) if m.group(1).isdigit() else _ZH_NUMBERS[m.group(1)]
        for m in _POINT_COUNT_ZH.finditer(text)
    ]
    return out


def point_count_problems(composed: ComposedAnswer) -> list[str]:
    n = len(composed.talking_points)
    wrong = [c for c in stated_point_counts(composed.answer) if c != n]
    if not wrong:
        return []
    return [
        f"The answer says there are {wrong[0]} talking point(s) but the list has {n}. Do not "
        "count the talking points in the answer."
    ]


def reconcile_point_count(answer: str, n_points: int) -> tuple[str, bool]:
    """Remove a count of talking points from the answer when it is not ``n_points``.

    With no talking points left, the sentence that refers to them is removed; otherwise
    only the number ("the two talking points" -> "the talking points").
    """
    if all(c == n_points for c in stated_point_counts(answer)):
        return answer, False
    if n_points == 0:
        kept = [s for s in sentences(answer) if not stated_point_counts(s)]
        return " ".join(s.strip() for s in kept), True

    def drop_number(m: re.Match[str]) -> str:
        count = m.group(1)
        value = int(count) if count.isdigit() else _NUMBER_WORDS.get(count.lower(), 0)
        return m.group(0) if value == n_points else m.group(2)

    def drop_number_zh(m: re.Match[str]) -> str:
        count = m.group(1)
        value = int(count) if count.isdigit() else _ZH_NUMBERS[count]
        return m.group(0) if value == n_points else m.group(2)

    fixed = _POINT_COUNT_ZH.sub(drop_number_zh, _POINT_COUNT.sub(drop_number, answer))
    return re.sub(r"\s{2,}", " ", fixed), True
