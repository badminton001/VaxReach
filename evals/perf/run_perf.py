"""Throughput and concurrency measurements of the running backend.

    uv run python evals/perf/run_perf.py                         # everything, default sizes
    uv run python evals/perf/run_perf.py --only predict,search    # some parts
    uv run python evals/perf/run_perf.py --label global-lock      # writes results-global-lock.json

Talks to a running backend (``--base-url``, default http://127.0.0.1:8000). Run it against
a backend that uses its own database (``MONGODB_DB=vaxreach_perf``) and drop that database
afterwards: every prediction and agent run is stored.

Three parts, sized so that the external APIs are called a moderate number of times:

* ``predict``: ``POST /api/v1/predict`` with the 14 sample residents' answers in turn,
  serially and with 8 concurrent clients. CPU only, no external API.
* ``search``: ``POST /api/v1/kb/search`` (vector search: one embedding call per request)
  with the RAG evaluation questions, serially and with 8 concurrent clients; then
  ``POST /api/v1/qa`` (one embedding and one language-model call) serially and with 4
  concurrent clients.
* ``agent``: one full outreach run alone, then 3 started at the same moment (different
  residents), each through ``POST /api/v1/agent/run``; reports each run's time, status
  and whether it finished within the agent time limit.
* ``burst`` (only when asked for): ``--burst N`` agent requests at the same moment, to see
  the concurrency limit (``AGENT_MAX_CONCURRENCY``) answer the extra ones with 429.

Latencies are measured by the client (wall clock per request). Results go to
``evals/perf/results/results[-label].json`` and ``RESULTS[-label].md``.
"""

# ruff: noqa: E501 - the report is built from long Markdown table rows

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
OUTREACH = "Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday."
AGENT_PROFILES = ["P-003", "P-001", "P-010"]


def percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summary(
    name: str, concurrency: int, latencies: list[float], errors: list[str], wall: float
) -> dict[str, Any]:
    n = len(latencies) + len(errors)
    return {
        "name": name,
        "concurrency": concurrency,
        "requests": n,
        "ok": len(latencies),
        "errors": len(errors),
        "error_kinds": sorted(set(errors)),
        "wall_s": round(wall, 2),
        "throughput_rps": round(len(latencies) / wall, 2) if wall else None,
        "p50_ms": round(percentile(latencies, 0.50) * 1000, 1),
        "p95_ms": round(percentile(latencies, 0.95) * 1000, 1),
        "p99_ms": round(percentile(latencies, 0.99) * 1000, 1),
        "mean_ms": round(statistics.fmean(latencies) * 1000, 1) if latencies else None,
        "max_ms": round(max(latencies) * 1000, 1) if latencies else None,
    }


async def load(
    client: httpx.AsyncClient,
    name: str,
    bodies: list[tuple[str, dict[str, Any]]],
    concurrency: int,
) -> dict[str, Any]:
    """Send every (path, body) once, ``concurrency`` at a time."""
    latencies: list[float] = []
    errors: list[str] = []
    queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
    for item in bodies:
        queue.put_nowait(item)

    async def worker() -> None:
        while not queue.empty():
            path, body = queue.get_nowait()
            started = time.perf_counter()
            try:
                r = await client.post(path, json=body)
                if r.status_code == 200:
                    latencies.append(time.perf_counter() - started)
                else:
                    code = (
                        r.json().get("error", {}).get("code", "")
                        if r.headers.get("content-type", "").startswith("application/json")
                        else ""
                    )
                    errors.append(f"{r.status_code} {code}".strip())
            except httpx.HTTPError as exc:
                errors.append(type(exc).__name__)

    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    result = summary(name, concurrency, latencies, errors, time.perf_counter() - started)
    print(
        f"{name:28} c={concurrency:<2} n={result['requests']:<4} ok={result['ok']:<4} "
        f"p50={result['p50_ms']:>8} ms p95={result['p95_ms']:>8} ms {result['throughput_rps']} req/s "
        f"errors={result['error_kinds']}",
        flush=True,
    )
    return result


async def part_predict(
    client: httpx.AsyncClient, n_serial: int, n_concurrent: int
) -> list[dict[str, Any]]:
    profiles = (await client.get("/api/v1/profiles")).json()
    answers = [p["answers"] for p in profiles]
    bodies = [
        ("/api/v1/predict", answers[i % len(answers)]) for i in range(max(n_serial, n_concurrent))
    ]
    await load(client, "predict (warm-up)", bodies[:10], 1)
    return [
        await load(client, "predict", bodies[:n_serial], 1),
        await load(client, "predict", bodies[:n_concurrent], 8),
    ]


async def part_search(client: httpx.AsyncClient, n_search: int, n_qa: int) -> list[dict[str, Any]]:
    questions = json.loads((ROOT / "evals/rag/questions.json").read_text(encoding="utf-8"))[
        "questions"
    ]
    texts = [q["question"] for q in questions]
    search = [
        ("/api/v1/kb/search", {"question": texts[i % len(texts)], "top_k": 5})
        for i in range(n_search)
    ]
    qa = [("/api/v1/qa", {"question": texts[i % len(texts)], "top_k": 5}) for i in range(n_qa)]
    return [
        await load(client, "kb/search (vector)", search, 1),
        await load(client, "kb/search (vector)", search, 8),
        await load(client, "qa", qa, 1),
        await load(client, "qa", qa, 4),
    ]


async def agent_run(
    client: httpx.AsyncClient, profile_id: str, started_at: float
) -> dict[str, Any]:
    t = time.perf_counter()
    try:
        r = await client.post(
            "/api/v1/agent/run", json={"message": OUTREACH, "profile_id": profile_id}
        )
    except httpx.HTTPError as exc:
        return {
            "profile_id": profile_id,
            "http": None,
            "error": type(exc).__name__,
            "seconds": round(time.perf_counter() - t, 1),
        }
    out: dict[str, Any] = {
        "profile_id": profile_id,
        "http": r.status_code,
        "start_offset_s": round(t - started_at, 2),
        "seconds": round(time.perf_counter() - t, 1),
    }
    if r.status_code == 200:
        f = r.json()
        out |= {
            "status": f["status"],
            "server_ms": f["stats"]["duration_ms"],
            "llm_calls": f["stats"]["llm_calls"],
            "tool_calls": f["stats"]["tool_calls"],
            "fallbacks": len(f["fallbacks"]),
            "errors": [e["code"] for e in f["errors"]],
        }
    else:
        out["error"] = (
            r.json().get("error", {}).get("code")
            if r.headers.get("content-type", "").startswith("application/json")
            else r.text[:200]
        )
    return out


async def part_agent(client: httpx.AsyncClient, timeout_s: float) -> dict[str, Any]:
    t0 = time.perf_counter()
    alone = await agent_run(client, AGENT_PROFILES[0], t0)
    print(f"agent alone: {alone}", flush=True)
    t0 = time.perf_counter()
    together = await asyncio.gather(*(agent_run(client, p, t0) for p in AGENT_PROFILES))
    for r in together:
        print(f"agent x3: {r}", flush=True)
    wall = time.perf_counter() - t0
    return {
        "time_limit_s": timeout_s,
        "alone": alone,
        "concurrent": list(together),
        "concurrent_wall_s": round(wall, 1),
        "all_completed": all(r.get("status") == "completed" for r in together),
        "any_over_limit": any(r.get("seconds", 0) > timeout_s for r in together),
    }


async def part_burst(client: httpx.AsyncClient, n: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    profiles = [AGENT_PROFILES[i % len(AGENT_PROFILES)] for i in range(n)]
    runs = await asyncio.gather(*(agent_run(client, p, t0) for p in profiles))
    for r in runs:
        print(f"burst: {r}", flush=True)
    return {
        "requests": n,
        "completed": sum(r.get("status") == "completed" for r in runs),
        "busy_429": sum(r.get("http") == 429 for r in runs),
        "other": sum(r.get("http") not in (200, 429) for r in runs),
        "busy_seconds": [r["seconds"] for r in runs if r.get("http") == 429],
        "wall_s": round(time.perf_counter() - t0, 1),
    }


def report(data: dict[str, Any]) -> str:
    lines = [
        "# Throughput and concurrency",
        "",
        f"Generated by `evals/perf/run_perf.py` against the live backend "
        f"({data['setup']}), on {data['machine']}. Client and "
        "backend on the same machine; latencies are wall-clock per request at the client.",
        "",
    ]
    if data.get("http"):
        lines += [
            "| endpoint | concurrent clients | requests | ok | errors | p50 (ms) | p95 (ms) | p99 (ms) | max (ms) | throughput (req/s) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in data["http"]:
            err = f"{r['errors']} ({', '.join(r['error_kinds'])})" if r["errors"] else "0"
            lines.append(
                f"| `{r['name']}` | {r['concurrency']} | {r['requests']} | {r['ok']} | {err} | {r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} | {r['max_ms']} | {r['throughput_rps']} |"
            )
        lines.append("")
    if data.get("agent"):
        a = data["agent"]
        lines += [
            f"Agent (`POST /api/v1/agent/run`, outreach plan with a follow-up; time limit {a['time_limit_s']:.0f} s):",
            "",
            "| run | resident | started at (s) | time (s) | status | model calls | tool calls | fallbacks | errors |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        rows = [("alone", a["alone"])] + [
            (f"3 at once #{i + 1}", r) for i, r in enumerate(a["concurrent"])
        ]
        for name, r in rows:
            lines.append(
                f"| {name} | {r['profile_id']} | {r.get('start_offset_s', 0)} | {r['seconds']} | {r.get('status') or r.get('error')} | {r.get('llm_calls', '')} | {r.get('tool_calls', '')} | {r.get('fallbacks', '')} | {', '.join(r.get('errors') or []) or '-'} |"
            )
        lines += [
            "",
            f"Three at once: all completed: {a['all_completed']}; wall time {a['concurrent_wall_s']} s; any over the time limit: {a['any_over_limit']}.",
            "",
        ]
    if data.get("burst"):
        b = data["burst"]
        lines += [
            f"Burst: {b['requests']} agent requests at once: {b['completed']} completed, "
            f"{b['busy_429']} refused at once with 429 `agent_busy` (after "
            f"{', '.join(str(s) for s in b['busy_seconds']) or '-'} s), {b['other']} other; "
            f"wall time {b['wall_s']} s.",
            "",
        ]
    return "\n".join(lines)


async def main_async(args: argparse.Namespace) -> int:
    parts = set(args.only.split(",")) if args.only else {"predict", "search", "agent"}
    timeout = httpx.Timeout(args.agent_timeout + 60, connect=10)
    async with httpx.AsyncClient(
        base_url=args.base_url, timeout=timeout, limits=httpx.Limits(max_connections=32)
    ) as client:
        health = (await client.get("/health")).json()
        checks = health["checks"]
        data: dict[str, Any] = {
            "generated": datetime.now(UTC).isoformat(timespec="seconds"),
            "setup": " + ".join(
                f"{checks[k].get('provider')} {checks[k].get('model')}"
                for k in ("llm", "embedding")
            ),
            "machine": f"{platform.system()} {platform.version()}, {platform.processor() or platform.machine()}",
            "http": [],
        }
        if "predict" in parts:
            data["http"] += await part_predict(client, args.predict_serial, args.predict_concurrent)
        if "search" in parts:
            data["http"] += await part_search(client, args.search, args.qa)
        if "agent" in parts:
            data["agent"] = await part_agent(client, args.agent_timeout)
        if "burst" in parts:
            data["burst"] = await part_burst(client, args.burst)
    OUT.mkdir(exist_ok=True)
    suffix = f"-{args.label}" if args.label else ""
    (OUT / f"results{suffix}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (OUT / f"RESULTS{suffix}.md").write_text(report(data) + "\n", encoding="utf-8")
    print(f"report in {OUT / f'RESULTS{suffix}.md'}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--only", default="", help="comma-separated: predict, search, agent, burst")
    parser.add_argument("--label", default="", help="suffix of the result files")
    parser.add_argument("--predict-serial", type=int, default=300)
    parser.add_argument("--predict-concurrent", type=int, default=400)
    parser.add_argument("--search", type=int, default=40, help="search requests per pass")
    parser.add_argument("--qa", type=int, default=12, help="question-answering requests per pass")
    parser.add_argument("--agent-timeout", type=float, default=150.0)
    parser.add_argument("--burst", type=int, default=5, help="agent requests in the burst part")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
