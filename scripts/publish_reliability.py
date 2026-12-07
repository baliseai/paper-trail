#!/usr/bin/env python3
"""Publish public Reliability-30 multi-trial variance aggregates to docs/data/reliability.json
and data/reliability.parquet without modifying any spec-frozen v2.1.0 core files.

Reads leak-free `*.reliability.public.json` scorecards produced by
`paper-trail-private/grader/grade_reliability.py`, maps each row to its public
leaderboard system id, strips any internal hostnames/ARNs/account IDs, sorts by
Strict (-1) mean descending, and writes:
  - docs/data/reliability.json
  - data/reliability.parquet (when pyarrow is installed)

Usage:
    python3 scripts/publish_reliability.py \
        --grades-dir ../paper-trail-private/grades/variance-10x-api-dev1-2026-12-05 \
        --as-of 2026-12-06
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEADERBOARD_PATH = ROOT / "docs" / "data" / "leaderboard.json"
SUBSET_PATH = ROOT / "data" / "reliability-subset.json"
OUT_JSON = ROOT / "docs" / "data" / "reliability.json"
OUT_PARQUET = ROOT / "data" / "reliability.parquet"

FORBIDDEN_RE = re.compile(
    r"dev1|dengenlabs|381492301031|arn:aws:|api\.dev1|api\.us1|vertesia\.io|@[a-z0-9.-]+\.[a-z]{2,}",
    re.IGNORECASE,
)

# Map filename stem fragment -> canonical leaderboard.json system id
STEM_TO_LEADERBOARD_ID = {
    "gemini-4-hydrogen": "studio-gemini-4-hydrogen-medium",
    "gemini-4-neon": "studio-gemini-4-neon-medium",
    "claude-fable-5.2": "studio-claude-fable-5.2-medium",
    "claude-opus-5.5": "studio-claude-opus-5.5-medium",
    "gpt-6.2-sol": "studio-gpt-6.2-sol-medium",
    "claude-sonnet-5.5": "studio-claude-sonnet-5.5-medium",
    "qwen4-max": "studio-qwen4-max-medium",
    "mistral-large-4.0": "studio-mistral-large-4.0-medium",
    "deepseek-v4.1-flash": "studio-deepseek-v4.1-flash-medium",
    "amazon-ergo-1.0": "studio-amazon-ergo-1.0-medium",
    "minimax-m4": "studio-minimax-m4-medium",
}


def scan_public(text: str, label: str) -> None:
    m = FORBIDDEN_RE.search(text)
    if m:
        raise ValueError(f"Public leak check failed in {label}: matched {m.group(0)!r}")


def match_leaderboard_id(stem: str) -> str:
    low = stem.lower()
    for frag, lid in STEM_TO_LEADERBOARD_ID.items():
        if frag in low:
            return lid
    return stem


def build_parquet(payload: dict) -> bool:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        return False

    rows = []
    for i, s in enumerate(payload["systems"], 1):
        bk = s["by_kind"]
        pk = s["pass_k"]
        rows.append({
            "rank": i,
            "id": s["id"],
            "model_label": s["model_label"],
            "harness_short": s["harness_short"],
            "reasoning_effort": s["reasoning_effort"],
            "context_layer": s["context_layer"],
            "n_questions": s["n_questions"],
            "trials_per_question": s["trials_per_question"],
            "total_runs": s["total_runs"],
            "strict_mean": s["strict_mean"],
            "strict_sd": s["strict_sd"],
            "strict_min": s["strict_min"],
            "strict_max": s["strict_max"],
            "no_penalty_mean": s["no_penalty_mean"],
            "no_penalty_sd": s["no_penalty_sd"],
            "correct": s["counts"]["correct"],
            "partial": s["counts"]["partial"],
            "wrong": s["counts"]["wrong"],
            "no_answer": s["counts"]["no_answer"],
            "pass1_pct": pk.get("1"),
            "pass5_pct": pk.get("5"),
            "pass10_pct": pk.get("10"),
            "pass_all_exact": s["pass_all_exact"],
            "pass_all_exact_pct": s["pass_all_exact_pct"],
            "flips": s["flips"],
            "flip_rate_pct": s["flip_rate_pct"],
            "timeouts": s["timeouts"],
            "infra_errors": s["infra_errors"],
            "infra_error_rate_pct": s["infra_error_rate_pct"],
            "median_s": s["median_s"],
            "p90_s": s["p90_s"],
            "input_tokens_per_q": s["input_tokens_per_q"],
            "cached_input_per_q": s["cached_input_per_q"],
            "output_tokens_per_q": s["output_tokens_per_q"],
            "kind1_mean": bk.get("1", {}).get("mean_strict"),
            "kind1_sd": bk.get("1", {}).get("sd_strict"),
            "kind2_mean": bk.get("2", {}).get("mean_strict"),
            "kind2_sd": bk.get("2", {}).get("sd_strict"),
            "kind3_mean": bk.get("3", {}).get("mean_strict"),
            "kind3_sd": bk.get("3", {}).get("sd_strict"),
            "kind4_mean": bk.get("4", {}).get("mean_strict"),
            "kind4_sd": bk.get("4", {}).get("sd_strict"),
            "kind5_mean": bk.get("5", {}).get("mean_strict"),
            "kind5_sd": bk.get("5", {}).get("sd_strict"),
            "hardcore_mean": bk.get("hardcore", {}).get("mean_strict"),
            "hardcore_sd": bk.get("hardcore", {}).get("sd_strict"),
        })
    pq.write_table(pa.Table.from_pylist(rows), OUT_PARQUET)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--grades-dir",
        default=str(ROOT.parent / "paper-trail-private" / "grades" / "variance-10x-api-dev1-2026-12-05"),
        help="Directory containing *.reliability.public.json files",
    )
    ap.add_argument("--as-of", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    args = ap.parse_args()

    grades_dir = Path(args.grades_dir).resolve()
    lb = json.loads(LEADERBOARD_PATH.read_text(encoding="utf-8"))
    lb_by_id = {s["id"]: s for s in lb["systems"]}
    subset = json.loads(SUBSET_PATH.read_text(encoding="utf-8"))

    systems = []
    for p in sorted(grades_dir.glob("*.reliability.public.json")):
        raw = json.loads(p.read_text(encoding="utf-8"))
        lid = match_leaderboard_id(raw.get("system_id") or p.name.replace(".reliability.public.json", ""))
        lb_row = lb_by_id.get(lid, {})
        sys_meta = raw.get("system") or {}
        systems.append({
            "id": lid,
            "model_label": lb_row.get("model_label") or sys_meta.get("model") or lid,
            "harness_short": lb_row.get("harness_short") or sys_meta.get("harness") or "Vertesia agent",
            "reasoning_effort": lb_row.get("reasoning_effort") or sys_meta.get("reasoning_effort") or "medium",
            "context_layer": lb_row.get("context_layer") or "Vertesia context layer",
            "n_questions": raw["n_questions"],
            "trials_per_question": raw["trials_per_question"],
            "total_runs": raw["total_runs"],
            "strict_mean": raw["strict"]["mean"],
            "strict_sd": raw["strict"]["sd"],
            "strict_min": raw["strict"]["min"],
            "strict_max": raw["strict"]["max"],
            "strict_trials": raw["strict"]["trials"],
            "no_penalty_mean": raw["no_penalty"]["mean"],
            "no_penalty_sd": raw["no_penalty"]["sd"],
            "counts": raw["counts"],
            "pass_k": raw["pass_k"],
            "pass_all_exact": raw["pass_all_exact"],
            "pass_all_exact_pct": raw["pass_all_exact_pct"],
            "flips": raw["flips"],
            "flip_rate_pct": raw["flip_rate_pct"],
            "timeouts": raw["timeouts"],
            "infra_errors": raw["infra_errors"],
            "infra_error_rate_pct": raw["infra_error_rate_pct"],
            "median_s": raw["median_s"],
            "p90_s": raw["p90_s"],
            "input_tokens_per_q": raw["input_tokens_per_q"],
            "cached_input_per_q": raw["cached_input_per_q"],
            "output_tokens_per_q": raw["output_tokens_per_q"],
            "by_kind": raw["by_kind"],
        })

    if not systems:
        raise SystemExit(f"No *.reliability.public.json files found in {grades_dir}")

    systems.sort(key=lambda s: (-s["strict_mean"], s["strict_sd"], -s["pass_all_exact"]))
    payload = {
        "suite": subset["name"],
        "version": "v2.1",
        "grader": "rubric-v2",
        "rubrics_version": "2.1-r6",
        "primary_metric": "strict",
        "as_of": args.as_of,
        "n_questions": subset["n_questions"],
        "n_open": subset["n_open"],
        "n_held_out": subset["n_held_out"],
        "n_hardcore": subset["n_hardcore"],
        "trials_per_question": max(s["trials_per_question"] for s in systems),
        "n_systems": len(systems),
        "kinds": lb["kinds"],
        "systems": systems,
    }

    text = json.dumps(payload, indent=1)
    scan_public(text, "docs/data/reliability.json")
    OUT_JSON.write_text(text + "\n", encoding="utf-8")
    wrote_pq = build_parquet(payload)
    print(f"Wrote {OUT_JSON} ({len(systems)} systems, {sum(s['total_runs'] for s in systems)} runs)")
    if wrote_pq:
        print(f"Wrote {OUT_PARQUET}")
    else:
        print("Note: pyarrow not installed in this Python; run with `uv run --with pyarrow` to write data/reliability.parquet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
