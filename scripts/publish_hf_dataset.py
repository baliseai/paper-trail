#!/usr/bin/env python3
"""Build v2.1 Parquet tables and stage/push the Hugging Face dataset `baliseai/paper-trail`.

Usage:
  # 1) Rebuild data/leaderboard.parquet & data/questions.parquet + stage upload folder:
  python3 scripts/publish_hf_dataset.py

  # 2) Stage AND push directly to https://huggingface.co/datasets/baliseai/paper-trail
  #    (requires HF_TOKEN env var or `huggingface-cli login`):
  HF_TOKEN=hf_... python3 scripts/publish_hf_dataset.py --push
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STAGE = Path(tempfile.gettempdir()) / "hf-paper-trail"


def build_parquets() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    lb = json.loads((ROOT / "docs" / "data" / "leaderboard.json").read_text(encoding="utf-8"))
    qs = json.loads((ROOT / "docs" / "data" / "questions.json").read_text(encoding="utf-8"))
    kinds = lb.get("kinds") or {
        "1": "Find a document or a fact",
        "2": "Read a clause",
        "3": "Count, list or total",
        "4": "Across libraries",
        "5": "Find, then act",
    }

    # 1. Verify zero held-out leaks in questions.json and write data/questions.parquet
    n_sys = lb.get("n_systems", len(lb.get("systems", [])))
    q_rows = []
    for q in qs:
        is_open = q.get("split") == "open"
        if not is_open:
            assert not q.get("answer"), f"LEAK: held-out question {q['id']} has answer!"
            assert not q.get("source_files"), f"LEAK: held-out question {q['id']} has source_files!"
        q_rows.append({
            "id": q["id"],
            "kind": int(q["kind"]),
            "kind_name": kinds.get(str(q["kind"]), ""),
            "question": q["question"],
            "split": "open" if is_open else "held-out",
            "difficulty": "hardcore" if q.get("hardcore") else "standard",
            "hardcore": bool(q.get("hardcore")),
            "solved_by": int(q["solved_by"]) if is_open and q.get("solved_by") is not None else None,
            "solved_of": int(n_sys) if is_open else None,
            "answer": q.get("answer") if is_open else None,
            "source_files": q.get("source_files") if is_open else None,
            "answer_note": (q.get("answer_note") or q.get("note")) if is_open else None,
        })
    pq.write_table(pa.Table.from_pylist(q_rows), ROOT / "data" / "questions.parquet")
    print(f"Wrote data/questions.parquet ({len(q_rows)} rows; 25 open, {len(q_rows) - 25} held-out, 0 leaks)")

    # 2. Write v2.1 data/leaderboard.parquet directly from docs/data/leaderboard.json (ranked by Strict -1)
    lb_rows = []
    rank, prev = 0, None
    for idx, s in enumerate(lb["systems"], 1):
        sc_str = f"{s['score_wrong_minus1']:.1f}"
        if sc_str != prev:
            rank, prev = idx, sc_str
        bk = s.get("by_kind") or {}
        bks = s.get("by_kind_strict") or {}
        lb_rows.append({
            "rank": rank,
            "id": s["id"],
            "name": s["name"],
            "run_date": s.get("run_date"),
            "agent_commit": s.get("agent_commit"),
            "harness_label": s["harness_label"],
            "harness_short": s.get("harness_short") or s["harness_label"],
            "test_method": s.get("test_method") or ("API" if s.get("input_tokens_per_q") is not None else "Browser"),
            "model_label": s["model_label"],
            "reasoning_effort": s.get("reasoning_effort"),
            "content_system": s["content_system"],
            "context_layer": s.get("context_layer") or s["content_system"],
            "retrieval": s.get("retrieval"),
            "n_questions": int(s.get("n_questions", lb.get("n_questions", 150))),
            "score_wrong_minus1": float(s["score_wrong_minus1"]),
            "score": float(s["score"]),
            "correct": int(s["correct"]),
            "partial": int(s["partial"]),
            "wrong": int(s["wrong"]),
            "no_answer": int(s["no_answer"]),
            "strict_kind1_find": float(bks["1"]) if "1" in bks else None,
            "strict_kind2_clause": float(bks["2"]) if "2" in bks else None,
            "strict_kind3_count": float(bks["3"]) if "3" in bks else None,
            "strict_kind4_cross": float(bks["4"]) if "4" in bks else None,
            "strict_kind5_act": float(bks["5"]) if "5" in bks else None,
            "score_kind1_find": float(bk["1"]) if "1" in bk else None,
            "score_kind2_clause": float(bk["2"]) if "2" in bk else None,
            "score_kind3_count": float(bk["3"]) if "3" in bk else None,
            "score_kind4_cross": float(bk["4"]) if "4" in bk else None,
            "score_kind5_act": float(bk["5"]) if "5" in bk else None,
            "hardcore_strict": float(s["hardcore_strict"]) if s.get("hardcore_strict") is not None else None,
            "open_split_strict": float(s["open_split_strict"]) if s.get("open_split_strict") is not None else None,
            "held_out_strict": float(s["held_out_strict"]) if s.get("held_out_strict") is not None else None,
            "hardcore": float(s["hardcore"]),
            "open_split": float(s["open_split"]),
            "held_out": float(s["held_out"]),
            "criterion_unanimity_pct": float(s["criterion_unanimity_pct"]) if s.get("criterion_unanimity_pct") is not None else None,
            "median_s": int(s["median_s"]) if s.get("median_s") is not None else None,
            "p90_s": int(s["p90_s"]) if s.get("p90_s") is not None else None,
            "time_limit_s": int(s["time_limit_s"]) if s.get("time_limit_s") is not None else None,
            "timeouts": int(s["timeouts"]) if s.get("timeouts") is not None else None,
            "input_tokens_per_q": int(s["input_tokens_per_q"]) if s.get("input_tokens_per_q") is not None else None,
            "cached_input_per_q": int(s["cached_input_per_q"]) if s.get("cached_input_per_q") is not None else None,
            "output_tokens_per_q": int(s["output_tokens_per_q"]) if s.get("output_tokens_per_q") is not None else None,
            "steps_mean": float(s["steps_mean"]) if s.get("steps_mean") is not None else None,
            "tool_calls_mean": float(s["tool_calls_mean"]) if s.get("tool_calls_mean") is not None else None,
            "cost_per_q_usd": float(s["cost_per_q_usd"]) if s.get("cost_per_q_usd") is not None else None,
            "cost_per_correct_usd": float(s["cost_per_correct_usd"]) if s.get("cost_per_correct_usd") is not None else None,
            "pareto_cost": bool(s.get("pareto_cost")),
        })
    pq.write_table(pa.Table.from_pylist(lb_rows), ROOT / "data" / "leaderboard.parquet")
    print(f"Wrote data/leaderboard.parquet ({len(lb_rows)} v2.1 systems)")

    # 3. Sanity-check data/documents.parquet has 9,832 raw rows and no extracted text
    docs_tbl = pq.read_table(ROOT / "data" / "documents.parquet")
    assert docs_tbl.num_rows == 9832, f"Expected 9832 documents, got {docs_tbl.num_rows}"
    assert "text" not in docs_tbl.column_names and "content_type" not in docs_tbl.column_names
    print(f"Verified data/documents.parquet ({docs_tbl.num_rows} raw rows, {len(docs_tbl.column_names)} metadata columns)")

    # 4. Sanity-check additive data/reliability.parquet if present (zero held-out leaks)
    rel_pq = ROOT / "data" / "reliability.parquet"
    if rel_pq.exists():
        rel_tbl = pq.read_table(rel_pq)
        assert rel_tbl.num_rows > 0, "reliability.parquet has 0 rows"
        for col in rel_tbl.column_names:
            assert not any(tok in col.lower() for tok in ("answer", "gold", "rubric")) or col == "no_answer", f"Unexpected column {col}"
        print(f"Verified data/reliability.parquet ({rel_tbl.num_rows} systems, {len(rel_tbl.column_names)} columns)")


def stage_dataset(stage_dir: Path) -> None:
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    (stage_dir / "data").mkdir()
    (stage_dir / "scripts").mkdir()

    copies = [
        (ROOT / "huggingface" / "README.md", stage_dir / "README.md"),
        (ROOT / "GRADING.md", stage_dir / "GRADING.md"),
        (ROOT / "CHANGELOG.md", stage_dir / "CHANGELOG.md"),
        (ROOT / "LICENSE", stage_dir / "LICENSE"),
        (ROOT / "docs" / "data" / "submission-template.json", stage_dir / "submission-template.json"),
        (ROOT / "data" / "questions.parquet", stage_dir / "data" / "questions.parquet"),
        (ROOT / "data" / "documents.parquet", stage_dir / "data" / "documents.parquet"),
        (ROOT / "data" / "leaderboard.parquet", stage_dir / "data" / "leaderboard.parquet"),
        (ROOT / "data" / "reliability.parquet", stage_dir / "data" / "reliability.parquet"),
        (ROOT / "data" / "reliability-subset.json", stage_dir / "data" / "reliability-subset.json"),
        (ROOT / "scripts" / "download_documents.py", stage_dir / "scripts" / "download_documents.py"),
        (ROOT / "scripts" / "run_custom.py", stage_dir / "scripts" / "run_custom.py"),
        (ROOT / "scripts" / "grade_open.py", stage_dir / "scripts" / "grade_open.py"),
        (ROOT / "scripts" / "validate_submission.py", stage_dir / "scripts" / "validate_submission.py"),
        (ROOT / "scripts" / "RUNBOOK.md", stage_dir / "scripts" / "RUNBOOK.md"),
    ]
    for src, dst in copies:
        if src.exists():
            shutil.copy2(src, dst)
        else:
            print(f"WARNING: missing {src}", file=sys.stderr)
    print(f"Staged clean Hugging Face dataset folder at: {stage_dir}")


def push_dataset(stage_dir: Path, repo_id: str) -> None:
    from huggingface_hub import HfApi

    token = os.environ.get("HF_TOKEN") or None
    api = HfApi(token=token)
    who = api.whoami()
    print(f"Authenticated on Hugging Face as: {who.get('name')}")
    api.create_repo(repo_id=repo_id, repo_type="dataset", exist_ok=True, private=False)
    api.upload_folder(
        repo_id=repo_id,
        repo_type="dataset",
        folder_path=str(stage_dir),
        commit_message="Publish Paper Trail v2.1 dataset (150 questions, 9,832 raw NASA document manifest, v2.1 Strict -1 rubric-v2 leaderboard)",
    )
    print(f"Published: https://huggingface.co/datasets/{repo_id}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage-dir", type=Path, default=DEFAULT_STAGE)
    ap.add_argument("--repo-id", default="baliseai/paper-trail")
    ap.add_argument("--push", action="store_true", help="Upload staged folder directly to Hugging Face Hub")
    args = ap.parse_args()

    build_parquets()
    stage_dataset(args.stage_dir)
    if args.push:
        push_dataset(args.stage_dir, args.repo_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
