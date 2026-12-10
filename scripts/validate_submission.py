#!/usr/bin/env python3
"""Validate a Paper Trail submission JSON before sending it for held-out grading.

Zero external dependencies (Python standard library only).

Usage:
    python scripts/validate_submission.py path/to/submission.json
    python scripts/validate_submission.py path/to/submission.json --check-open
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
QUESTIONS_PATH = os.path.join(ROOT, "docs", "data", "questions.json")
RELIABILITY_SPEC_PATH = os.path.join(ROOT, "data", "reliability-subset.json")
DOCUMENTS_PATH = os.path.join(ROOT, "docs", "data", "documents.json")
VALID_SCHEMA_MODES = ("auto", "human_authored", "reference")


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("submission", help="Path to filled submission JSON file")
    ap.add_argument("--check-open", action="store_true", help="Print side-by-side comparison on the open questions")
    ap.add_argument("--reliability", action="store_true", help="Validate as a multi-trial reliability-30 submission (auto-detected if 'trials' is present)")
    args = ap.parse_args()

    errors = []
    warnings = []

    try:
        sub = load_json(args.submission)
    except Exception as e:
        print(f"ERROR: Could not parse JSON: {e}", file=sys.stderr)
        sys.exit(2)

    questions = load_json(QUESTIONS_PATH)
    q_by_id = {q["id"]: q for q in questions}
    expected_ids = [q["id"] for q in questions]

    valid_paths = set()
    if os.path.exists(DOCUMENTS_PATH):
        docs = load_json(DOCUMENTS_PATH)
        valid_paths = {d["path"] for d in docs}

    # 1. Validate system metadata
    sys_block = sub.get("system")
    if not isinstance(sys_block, dict):
        errors.append("Missing or invalid top-level 'system' object.")
    else:
        for field in ("name", "harness", "model", "content_system", "retrieval", "run_date"):
            val = sys_block.get(field)
            if not isinstance(val, str) or not val.strip() or val.strip().startswith("Your ") or "The agent or assistant" in val:
                errors.append(f"system.{field} must be filled in with your actual system metadata.")
        ing = sys_block.get("ingestion")
        if not isinstance(ing, dict):
            errors.append("Missing system.ingestion object.")
        else:
            if not isinstance(ing.get("no_human_categorization"), bool):
                errors.append("system.ingestion.no_human_categorization must be true or false (boolean).")
            sm = ing.get("schema_mode")
            if sm not in VALID_SCHEMA_MODES:
                errors.append(
                    "system.ingestion.schema_mode must be one of: "
                    + ", ".join(VALID_SCHEMA_MODES)
                    + f" (got {sm!r})."
                )
            desc = ing.get("description")
            if not isinstance(desc, str) or not desc.strip() or desc.startswith("How the library was ingested"):
                errors.append("system.ingestion.description must describe how the library was ingested.")

    # 2. Validate answers (or multi-trial reliability-30 runs)
    is_reliability = args.reliability or (isinstance(sub.get("trials"), list) and len(sub.get("trials")) > 0)
    if is_reliability:
        spec = load_json(RELIABILITY_SPEC_PATH)
        rel_ids = spec["ids"]
        min_trials = spec.get("min_trials", 5)
        trials = sub.get("trials")
        if not isinstance(trials, list) or not trials:
            errors.append("Reliability submission must include a non-empty top-level 'trials' list.")
            trials = []
        k_declared = (sys_block or {}).get("trials_per_question")
        trial_nums = sorted({t.get("trial") for t in trials if isinstance(t, dict) and isinstance(t.get("trial"), int)})
        k = k_declared if isinstance(k_declared, int) and k_declared >= 1 else (max(trial_nums) if trial_nums else 0)
        if k < min_trials:
            warnings.append(f"Reliability-30 requires at least {min_trials} trials per question (found k={k}).")
        seen_pairs = set()
        empty_answers = 0
        bad_source_paths = []
        over_limit = []
        ans_by_id = {}
        for i, item in enumerate(trials):
            if not isinstance(item, dict):
                errors.append(f"trials[{i}] is not an object.")
                continue
            qid = item.get("id")
            tr = item.get("trial")
            if qid not in q_by_id:
                errors.append(f"trials[{i}] has unknown question id: {qid!r}")
                continue
            if not isinstance(tr, int) or tr < 1:
                errors.append(f"trials[{i}] ({qid}): 'trial' must be a positive integer.")
                continue
            if (qid, tr) in seen_pairs:
                errors.append(f"Duplicate trial entry for ({qid}, trial={tr}).")
                continue
            seen_pairs.add((qid, tr))
            if tr == 1:
                ans_by_id[qid] = item
            ans_text = item.get("answer")
            if not isinstance(ans_text, str):
                errors.append(f"{qid}#t{tr}: 'answer' must be a string.")
            elif not ans_text.strip():
                empty_answers += 1
            srcs = item.get("sources")
            if not isinstance(srcs, list) or not all(isinstance(s, str) for s in srcs):
                errors.append(f"{qid}#t{tr}: 'sources' must be a list of strings.")
            elif valid_paths:
                for s in srcs:
                    if s not in valid_paths:
                        bad_source_paths.append((f"{qid}#t{tr}", s))
            secs = item.get("seconds")
            if secs is not None:
                if not isinstance(secs, (int, float)) or secs < 0:
                    errors.append(f"{qid}#t{tr}: 'seconds' must be non-negative or null.")
                elif secs > 3600:
                    over_limit.append((f"{qid}#t{tr}", secs))
        expected_pairs = [(qid, tr) for qid in rel_ids for tr in range(1, k + 1)]
        missing_pairs = [p for p in expected_pairs if p not in seen_pairs]
        if missing_pairs:
            errors.append(f"Missing {len(missing_pairs)} (id, trial) pair(s) for reliability-30 x {k}: " +
                          ", ".join(f"{q}#t{t}" for q, t in missing_pairs[:10]) + (" ..." if len(missing_pairs) > 10 else ""))
        if empty_answers:
            warnings.append(f"{empty_answers} trial(s) have an empty answer string (will be graded 'No answer').")
        if over_limit:
            warnings.append(f"{len(over_limit)} trial(s) exceeded 3,600 s: " + ", ".join(f"{q} ({s}s)" for q, s in over_limit[:5]))
        if bad_source_paths:
            warnings.append(f"{len(bad_source_paths)} cited source(s) do not match documents.json.")
        print(f"Validated reliability-30: {len(seen_pairs)}/{len(expected_pairs)} (question, trial) entries (k={k}).")
        if warnings:
            print("\nWarnings:")
            for w in warnings:
                print(f"  - {w}")
        if errors:
            print("\nErrors:")
            for e in errors:
                print(f"  - {e}")
            sys.exit(1)
        print("OK: reliability-30 submission format is valid.")
        return

    answers = sub.get("answers")
    if not isinstance(answers, list):
        errors.append("Missing or invalid top-level 'answers' list.")
        answers = []

    seen = set()
    ans_by_id = {}
    empty_answers = 0
    bad_source_paths = []
    over_limit = []

    for i, item in enumerate(answers):
        if not isinstance(item, dict):
            errors.append(f"answers[{i}] is not an object.")
            continue
        qid = item.get("id")
        if qid not in q_by_id:
            errors.append(f"answers[{i}] has unknown question id: {qid!r}")
            continue
        if qid in seen:
            errors.append(f"Duplicate answer for question id: {qid}")
            continue
        seen.add(qid)
        ans_by_id[qid] = item

        ans_text = item.get("answer")
        if not isinstance(ans_text, str):
            errors.append(f"{qid}: 'answer' must be a string.")
        elif not ans_text.strip():
            empty_answers += 1

        srcs = item.get("sources")
        if not isinstance(srcs, list) or not all(isinstance(s, str) for s in srcs):
            errors.append(f"{qid}: 'sources' must be a list of strings (library paths).")
        elif valid_paths:
            for s in srcs:
                if s not in valid_paths:
                    bad_source_paths.append((qid, s))

        secs = item.get("seconds")
        if secs is not None:
            if not isinstance(secs, (int, float)) or secs < 0:
                errors.append(f"{qid}: 'seconds' must be a non-negative number or null.")
            elif secs > 3600:
                over_limit.append((qid, secs))

        for tok_field in ("input_tokens", "output_tokens"):
            tv = item.get(tok_field)
            if tv is not None and (not isinstance(tv, (int, float)) or tv < 0):
                errors.append(f"{qid}: '{tok_field}' must be a non-negative number or null.")

    missing = [qid for qid in expected_ids if qid not in seen]
    if missing:
        errors.append(f"Missing {len(missing)} question(s): {', '.join(missing[:10])}" + (" ..." if len(missing) > 10 else ""))

    if empty_answers:
        warnings.append(f"{empty_answers} question(s) have an empty answer string (will be graded 'No answer').")
    if over_limit:
        warnings.append(f"{len(over_limit)} run(s) exceeded the 3,600 s (one-hour) time limit: " +
                        ", ".join(f"{q} ({s}s)" for q, s in over_limit[:5]))
    if bad_source_paths:
        warnings.append(f"{len(bad_source_paths)} cited source(s) do not match exact library paths in documents.json "
                        f"(e.g. {bad_source_paths[0][0]}: {bad_source_paths[0][1]!r}).")

    # Summary
    print(f"Validated {len(seen)}/{len(expected_ids)} questions.")
    if warnings:
        print("\nWarnings:")
        for w in warnings:
            print(f"  - {w}")
    if errors:
        print("\nErrors:")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)

    print("OK: submission format is valid.")

    if args.check_open:
        print(f"\n=== Open Questions Check ({sum(q['split'] == 'open' for q in questions)}) ===")
        for q in questions:
            if q["split"] != "open":
                continue
            item = ans_by_id.get(q["id"], {})
            ans_preview = (item.get("answer") or "").replace("\n", " ").strip()[:240]
            print(f"\n[{q['id']} · {q['kind_name']}] {q['question']}")
            print(f"  Gold  : {q['answer']}")
            print(f"  Yours : {ans_preview}")


if __name__ == "__main__":
    main()
