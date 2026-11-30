#!/usr/bin/env python3
"""Paper Trail v2.1 Baseline 2: Claude Code (`claude -p`) over Amazon S3 raw files.

Strict benchmark rules:
- Raw-only S3 corpus: syncs the exact 9,832-file folder tree from `./library` to
  `s3://<bucket>/...` with zero pre-indexing, zero pre-extracted text, and zero manual
  categorization or metadata edits.
- Fresh isolated temp workspace per question: each question runs in a brand-new empty
  temp directory that is wiped immediately after completion so no local index or cache
  accumulates across questions.
- Model & harness: `claude -p` with `claude-opus-5-5` (`--effort medium`), web search
  disabled (`--disallowedTools WebSearch,WebFetch`), safe mode (no personal hooks,
  memory, plugins, or MCP servers), read-only S3 access (`aws s3` / `boto3` + `pdftotext`
  / `pypdf` / `tesseract`), 3,600 s hard cap per question, resumable checkpoints.

Usage:
    # 1. Create bucket (if needed) and sync exact 9,832 raw files to S3:
    python scripts/baselines/run_claude_code_s3.py sync \
        --bucket balise-paper-trail-v21-raw --profile prod-use1 --region us-east-1

    # 2. Qualify on the 25 open questions first:
    python scripts/baselines/run_claude_code_s3.py run \
        --bucket balise-paper-trail-v21-raw --profile prod-use1 --split open --workers 2

    # 3. Run all 150 questions (resumes from checkpoint):
    python scripts/baselines/run_claude_code_s3.py run \
        --bucket balise-paper-trail-v21-raw --profile prod-use1 --workers 2
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUESTIONS = ROOT / "docs" / "data" / "questions.json"
DEFAULT_DOCUMENTS = ROOT / "docs" / "data" / "documents.json"
DEFAULT_LIBRARY = ROOT / "library"
DEFAULT_OUT_DIR = ROOT / "runs"
DEFAULT_SYSTEM_ID = "claude-code-opus-5.5-medium-s3-v21"
DEFAULT_VENV_BIN = Path("/Users/ebarroca/.cache/paper-trail-venv/bin")

REFERENCE_DATE = "23 November 2026"


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def build_system_prompt(bucket: str, region: str) -> str:
    return (
        f"Treat today as {REFERENCE_DATE}. "
        "You are answering a benchmark question strictly from a raw 9,832-file NASA document library "
        f"stored in Amazon S3 at s3://{bucket}/ (region {region}). "
        "Rules:\n"
        "1. Answer ONLY from the documents in s3://{bucket}/. Do NOT use web search, web fetch, "
        "outside knowledge, or any local files outside your current empty temporary working directory.\n"
        "2. Do NOT write to, modify, or delete anything in S3—read-only S3 operations only "
        "(e.g., `aws s3 ls`, `aws s3 cp`, `aws s3api list-objects-v2`, or Python `boto3`).\n"
        "3. You may download candidate files from S3 into your current temporary working directory "
        "and inspect them with `pdftotext`, Python `pypdf`, `tesseract` (for .tif/.jpg scans), "
        "or standard shell utilities (`rg`, `grep`, `python3`).\n"
        "4. Work methodically: inspect the S3 folder structure first, narrow down relevant folders/files, "
        "verify exact figures, dates, clauses, and document identifiers directly from the source files.\n"
        "5. Cite the exact S3 relative library paths (e.g., `Agreements/Active/HQ/...pdf`) you relied on.\n"
        "6. If after thorough searching the answer cannot be found in the S3 library, clearly state that "
        "rather than guessing."
    ).format(bucket=bucket)


def cmd_sync(args) -> int:
    library_dir = Path(args.library)
    docs = load_json(Path(args.documents))
    expected_paths = {d["path"] for d in docs}

    missing = [p for p in expected_paths if not (library_dir / p).exists()]
    if missing:
        print(f"ERROR: {len(missing)} corpus files missing from {library_dir} (first 5: {missing[:5]})", file=sys.stderr)
        return 1

    env = dict(os.environ)
    if args.profile:
        env["AWS_PROFILE"] = args.profile
    env["AWS_DEFAULT_REGION"] = args.region

    # Verify AWS credentials
    ident = subprocess.run(["aws", "sts", "get-caller-identity"], env=env, capture_output=True, text=True)
    if ident.returncode != 0:
        print(f"ERROR: AWS auth failed:\n{ident.stderr}", file=sys.stderr)
        return 1
    print("AWS identity:", ident.stdout.strip())

    # Check or create bucket
    head = subprocess.run(["aws", "s3api", "head-bucket", "--bucket", args.bucket], env=env, capture_output=True, text=True)
    if head.returncode != 0:
        print(f"Creating S3 bucket s3://{args.bucket} in {args.region}...")
        create_cmd = ["aws", "s3api", "create-bucket", "--bucket", args.bucket, "--region", args.region]
        if args.region != "us-east-1":
            create_cmd += ["--create-bucket-configuration", f"LocationConstraint={args.region}"]
        res = subprocess.run(create_cmd, env=env, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"ERROR creating bucket:\n{res.stderr}", file=sys.stderr)
            return 1
        # Enforce block public access
        subprocess.run(
            [
                "aws", "s3api", "put-public-access-block",
                "--bucket", args.bucket,
                "--public-access-block-configuration",
                "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true",
            ],
            env=env,
            check=True,
        )
        print(f"Created private bucket s3://{args.bucket}")
    else:
        print(f"Bucket s3://{args.bucket} already exists.")

    # Sync exact 9,832 raw files (exclude downloader metadata/cache)
    sync_cmd = [
        "aws", "s3", "sync",
        str(library_dir) + "/",
        f"s3://{args.bucket}/",
        "--exclude", "_download-report.json",
        "--exclude", "_sources/*",
        "--exclude", "*.DS_Store",
        "--delete",
    ]
    print("Running:", " ".join(sync_cmd), flush=True)
    res = subprocess.run(sync_cmd, env=env)
    if res.returncode != 0:
        return res.returncode

    # Verify exact object count in S3
    import boto3
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    s3 = session.client("s3")
    keys = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=args.bucket):
        for obj in page.get("Contents", []):
            keys.add(obj["Key"])

    extra = keys - expected_paths
    missing_s3 = expected_paths - keys
    print(f"S3 verification: {len(keys)} objects in s3://{args.bucket}/ (expected {len(expected_paths)})")
    if extra or missing_s3:
        print(f"WARNING: extra={len(extra)} (sample {list(extra)[:5]}), missing={len(missing_s3)} (sample {list(missing_s3)[:5]})", file=sys.stderr)
        return 1
    print("OK: S3 bucket matches the exact 9,832 raw corpus files.")
    return 0


def parse_stream_json(stdout_text: str, valid_paths: set[str]) -> dict:
    tool_calls = 0
    assistant_turns = 0
    result_obj = None
    last_text_chunks: list[str] = []

    for line in stdout_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = ev.get("type")
        if etype == "assistant":
            assistant_turns += 1
            msg = ev.get("message") or {}
            for block in msg.get("content") or []:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "tool_use":
                    tool_calls += 1
                elif btype == "text" and block.get("text"):
                    last_text_chunks.append(block["text"])
        elif etype == "result":
            result_obj = ev

    answer = ""
    input_tokens = None
    cached_input_tokens = None
    output_tokens = None
    llm_calls = assistant_turns or None
    is_error = False
    error_msg = None

    if isinstance(result_obj, dict):
        answer = str(result_obj.get("result") or "").strip()
        is_error = bool(result_obj.get("is_error"))
        if is_error:
            error_msg = f"claude_error: {answer[:300]}"
        if result_obj.get("num_turns") is not None:
            llm_calls = int(result_obj["num_turns"])

        # Prefer modelUsage aggregate (covers all turns cleanly); fall back to top-level usage.
        mu = result_obj.get("modelUsage")
        if isinstance(mu, dict) and mu:
            tot_in = 0
            tot_cached = 0
            tot_out = 0
            for mdata in mu.values():
                if not isinstance(mdata, dict):
                    continue
                fresh = int(mdata.get("inputTokens") or 0) + int(mdata.get("cacheCreationInputTokens") or 0)
                cached = int(mdata.get("cacheReadInputTokens") or 0)
                tot_in += fresh + cached
                tot_cached += cached
                tot_out += int(mdata.get("outputTokens") or 0)
            input_tokens = tot_in
            cached_input_tokens = tot_cached
            output_tokens = tot_out
        else:
            u = result_obj.get("usage") or {}
            if u:
                fresh = int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
                cached = int(u.get("cache_read_input_tokens") or 0)
                input_tokens = fresh + cached
                cached_input_tokens = cached
                output_tokens = int(u.get("output_tokens") or 0)

    if not answer and last_text_chunks:
        answer = last_text_chunks[-1].strip()

    # Extract exact cited manifest paths present in the answer
    sources = sorted({p for p in valid_paths if p in answer})

    out = {
        "answer": "" if is_error else answer,
        "sources": sources,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_input_tokens,
        "output_tokens": output_tokens,
        "tool_calls": tool_calls,
        "llm_calls": llm_calls,
    }
    if error_msg:
        out["error"] = error_msg
    return out


def run_one_question(
    q: dict,
    bucket: str,
    region: str,
    profile: str | None,
    model: str,
    effort: str,
    time_limit: int,
    valid_paths: set[str],
    claude_bin: str,
) -> dict:
    qid = q["id"]
    question_text = q["question"]  # exact verbatim question, typos included

    rec = {
        "id": qid,
        "answer": "",
        "sources": [],
        "seconds": None,
        "input_tokens": None,
        "cached_input_tokens": None,
        "output_tokens": None,
        "tool_calls": None,
        "llm_calls": None,
        "hit_time_limit": False,
    }

    tmp_dir = tempfile.mkdtemp(prefix=f"pt-s3-{qid}-")
    env = dict(os.environ)
    if profile:
        env["AWS_PROFILE"] = profile
    env["AWS_DEFAULT_REGION"] = region
    env["PAPER_TRAIL_S3_BUCKET"] = bucket
    if DEFAULT_VENV_BIN.exists():
        env["PATH"] = f"{DEFAULT_VENV_BIN}:{env.get('PATH', '')}"

    cmd = [
        claude_bin,
        "-p",
        "--model", model,
        "--effort", effort,
        "--output-format", "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--safe-mode",
        "--strict-mcp-config",
        "--no-chrome",
        "--disable-slash-commands",
        "--permission-mode", "bypassPermissions",
        "--tools", "Bash,Read,Glob,Grep",
        "--disallowedTools", "WebSearch,WebFetch",
        "--system-prompt", build_system_prompt(bucket, region),
        question_text,
    ]

    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=tmp_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=time_limit)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            stdout, stderr = proc.communicate()
            elapsed = round(time.monotonic() - t0, 1)
            parsed = parse_stream_json(stdout or "", valid_paths)
            rec.update({
                "seconds": elapsed,
                "hit_time_limit": True,
                "input_tokens": parsed.get("input_tokens"),
                "cached_input_tokens": parsed.get("cached_input_tokens"),
                "output_tokens": parsed.get("output_tokens"),
                "tool_calls": parsed.get("tool_calls"),
                "llm_calls": parsed.get("llm_calls"),
            })
            return rec

        elapsed = round(time.monotonic() - t0, 1)
        parsed = parse_stream_json(stdout or "", valid_paths)
        rec.update(parsed)
        rec["seconds"] = elapsed
        if proc.returncode != 0 and not rec.get("error"):
            rec["error"] = f"exit {proc.returncode}: {(stderr or '').strip()[-300:]}"
        return rec
    finally:
        # Strictly wipe the per-question temp directory so no index/files accumulate across runs
        shutil.rmtree(tmp_dir, ignore_errors=True)


def is_done(item: dict) -> bool:
    return bool((item.get("answer") or "").strip()) or bool(item.get("hit_time_limit"))


def blank_record(qid: str) -> dict:
    return {
        "id": qid,
        "answer": "",
        "sources": [],
        "seconds": None,
        "input_tokens": None,
        "cached_input_tokens": None,
        "output_tokens": None,
        "tool_calls": None,
        "llm_calls": None,
        "hit_time_limit": False,
    }


def cmd_run(args) -> int:
    claude_bin = shutil.which("claude")
    if not claude_bin:
        sys.exit("ERROR: `claude` CLI not found in PATH")
    ver = subprocess.check_output([claude_bin, "--version"], text=True).strip()

    docs = load_json(Path(args.documents))
    valid_paths = {d["path"] for d in docs}
    questions = load_json(Path(args.questions))

    selected = list(questions)
    if args.split:
        selected = [q for q in selected if q["split"] == args.split]
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        unknown = wanted - {q["id"] for q in questions}
        if unknown:
            sys.exit(f"Unknown question id(s): {', '.join(sorted(unknown))}")
        selected = [q for q in selected if q["id"] in wanted]

    system_block = {
        "name": args.name,
        "harness": "Claude Code",
        "harness_version": ver,
        "model": args.model,
        "reasoning_effort": args.effort,
        "content_system": "Amazon S3",
        "retrieval": (
            "Read-only Amazon S3 access via aws s3 / boto3 with local pdftotext, pypdf, and tesseract "
            "inside a fresh wiped temp directory per question; web search off"
        ),
        "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "ingestion": {
            "no_human_categorization": True,
            "schema_mode": "auto",
            "description": (
                f"Raw sync of all {len(docs)} NASA library files (9,663 PDFs, 1 HTML, 130 JPGs, 38 TIFFs) "
                "preserving exact folder hierarchy into a private Amazon S3 bucket with zero pre-indexing, "
                "zero pre-extracted text, and zero manual categorization or metadata edits. Each question "
                "runs in an isolated empty temp directory wiped immediately after completion."
            ),
        },
    }

    out_path = Path(args.out_dir) / f"{args.system_id}.json"
    records: dict[str, dict] = {}
    if out_path.exists():
        prev = load_json(out_path)
        for a in prev.get("answers", []):
            if isinstance(a, dict) and "id" in a:
                records[a["id"]] = a

    def save_checkpoint():
        payload = {
            "system": system_block,
            "answers": [records.get(q["id"]) or blank_record(q["id"]) for q in questions],
        }
        atomic_write_json(out_path, payload)

    todo = [q for q in selected if args.force or not is_done(records.get(q["id"], {}))]
    total = len(selected)
    finished = total - len(todo)
    print(
        f"{args.system_id}: model={args.model} effort={args.effort} bucket=s3://{args.bucket} "
        f"| {finished}/{total} done, {len(todo)} to run (workers={args.workers})",
        flush=True,
    )
    save_checkpoint()

    lock = threading.Lock()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(
                run_one_question,
                q,
                args.bucket,
                args.region,
                args.profile,
                args.model,
                args.effort,
                args.time_limit,
                valid_paths,
                claude_bin,
            ): q
            for q in todo
        }
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            with lock:
                records[rec["id"]] = rec
                finished += 1
                save_checkpoint()
            state_lbl = (
                "TIMEOUT" if rec.get("hit_time_limit")
                else "ERROR" if rec.get("error")
                else "ok" if rec.get("answer")
                else "empty"
            )
            toks = f"in={rec.get('input_tokens')} cached={rec.get('cached_input_tokens')} out={rec.get('output_tokens')} tools={rec.get('tool_calls')} turns={rec.get('llm_calls')}"
            err = f"  {rec['error']}" if rec.get("error") else ""
            print(f"[{finished:3d}/{total}] {rec['id']:4s} {state_lbl:7s} {rec.get('seconds') or 0:6.1f}s  {toks}{err}", flush=True)

    failed = sum(1 for q in selected if records.get(q["id"], {}).get("error"))
    timeouts = sum(1 for q in selected if records.get(q["id"], {}).get("hit_time_limit"))
    print(f"Wrote {out_path} ({timeouts} timeouts, {failed} errors).")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sync = sub.add_parser("sync", help="Create S3 bucket if needed and sync exact 9,832 raw files")
    p_sync.add_argument("--bucket", required=True)
    p_sync.add_argument("--region", default="us-east-1")
    p_sync.add_argument("--profile", default="prod-use1")
    p_sync.add_argument("--library", default=str(DEFAULT_LIBRARY))
    p_sync.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    p_sync.set_defaults(func=cmd_sync)

    p_run = sub.add_parser("run", help="Run Paper Trail questions with Claude Code over raw S3")
    p_run.add_argument("--bucket", required=True)
    p_run.add_argument("--region", default="us-east-1")
    p_run.add_argument("--profile", default="prod-use1")
    p_run.add_argument("--system-id", default=DEFAULT_SYSTEM_ID)
    p_run.add_argument("--name", default="Claude Code · Claude Opus 5.5 medium (Amazon S3)")
    p_run.add_argument("--model", default="claude-opus-5-5")
    p_run.add_argument("--effort", default="medium")
    p_run.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    p_run.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    p_run.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_run.add_argument("--split", choices=["open", "held-out"], default=None)
    p_run.add_argument("--ids", default=None)
    p_run.add_argument("--workers", type=int, default=2)
    p_run.add_argument("--time-limit", type=int, default=3600)
    p_run.add_argument("--force", action="store_true")
    p_run.set_defaults(func=cmd_run)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
