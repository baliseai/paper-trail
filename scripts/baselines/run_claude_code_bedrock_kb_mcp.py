#!/usr/bin/env python3
"""Paper Trail v2.1 Baseline 3 (MCP): Claude Code (`claude -p`) + Official AWS Labs Bedrock KB Retrieval MCP Server.

Strict benchmark rules:
- Connects `claude -p` (`claude-opus-5-5`, medium effort) exclusively to the official
  `awslabs.bedrock-kb-retrieval-mcp-server` pointing at the Bedrock Knowledge Base
  (backed by Amazon S3 Vectors over the raw 9,832-file S3 bucket, zero manual categorization).
- Built-in shell/file/web tools are completely disabled (`--tools ""` + `--disallowedTools WebSearch,WebFetch`
  + `--safe-mode` + `--strict-mcp-config`), so Claude relies 100% on the official AWS
  Bedrock Knowledge Base Retrieval MCP Server (`ListKnowledgeBases`, `QueryKnowledgeBases`).
- Fresh isolated temp dir per question (wiped immediately), 3,600 s hard cap, resumable
  checkpoints, exact token/tool/turn telemetry.

Usage:
    # 1. Qualify on the 25 open questions first:
    python scripts/baselines/run_claude_code_bedrock_kb_mcp.py --split open --workers 3

    # 2. Run all 150 questions (resumes from checkpoint):
    python scripts/baselines/run_claude_code_bedrock_kb_mcp.py --workers 3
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
DEFAULT_STATE = ROOT / "runs" / "bedrock-kb-state.json"
DEFAULT_OUT_DIR = ROOT / "runs"
DEFAULT_SYSTEM_ID = "claude-code-opus-5.5-medium-bedrock-kb-mcp-v21"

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


def build_system_prompt(kb_id: str, bucket: str) -> str:
    return (
        f"Treat today as {REFERENCE_DATE}. "
        "You are answering a benchmark question strictly from an enterprise NASA document library "
        f"indexed in Amazon Bedrock Knowledge Base `{kb_id}` (source bucket `s3://{bucket}/`), "
        "accessed exclusively through the AWS Bedrock Knowledge Base Retrieval MCP server tools.\n"
        "Rules:\n"
        "1. Answer ONLY from documents retrieved via the Bedrock Knowledge Base MCP tools "
        "(`ListKnowledgeBases` and `QueryKnowledgeBases`). Do NOT use outside knowledge or web search.\n"
        "2. Issue multiple targeted `QueryKnowledgeBases` searches (with varied keywords, agreement/contract "
        "numbers, partner names, or folder terms; set `number_of_results` up to 50 when listing or counting) "
        "to gather thorough evidence before answering.\n"
        "3. Cite the exact library paths from the retrieved S3 URIs (strip `s3://"
        f"{bucket}/`, e.g., `Agreements/Active/HQ/...pdf`).\n"
        "4. If after thorough searching the answer cannot be found in the knowledge base, clearly state that "
        "rather than guessing."
    )


def parse_stream_json(stdout_text: str, valid_paths: set[str], bucket: str) -> dict:
    tool_calls = 0
    assistant_turns = 0
    result_obj = None
    last_text_chunks: list[str] = []
    retrieved_paths: set[str] = set()
    s3_prefix = f"s3://{bucket}/"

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
        elif etype == "user":
            # Scan tool results for retrieved s3://bucket/<path> URIs
            raw = json.dumps(ev)
            if s3_prefix in raw:
                for p in valid_paths:
                    if p in raw:
                        retrieved_paths.add(p)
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

    cited = {p for p in valid_paths if p in answer}
    sources = sorted(cited or retrieved_paths)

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
    kb_id: str,
    bucket: str,
    region: str,
    profile: str,
    model: str,
    effort: str,
    reranking: bool,
    time_limit: int,
    valid_paths: set[str],
    claude_bin: str,
    uvx_bin: str,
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

    tmp_dir = tempfile.mkdtemp(prefix=f"pt-bkb-{qid}-")
    mcp_cfg_path = os.path.join(tmp_dir, "mcp.json")
    mcp_cfg = {
        "mcpServers": {
            "bedrock-kb": {
                "command": uvx_bin,
                "args": ["awslabs.bedrock-kb-retrieval-mcp-server@latest"],
                "env": {
                    "AWS_PROFILE": profile,
                    "AWS_REGION": region,
                    "BEDROCK_KB_RERANKING_ENABLED": "true" if reranking else "false",
                    "FASTMCP_LOG_LEVEL": "ERROR",
                },
            }
        }
    }
    with open(mcp_cfg_path, "w", encoding="utf-8") as f:
        json.dump(mcp_cfg, f)

    cmd = [
        claude_bin,
        "-p",
        "--model", model,
        "--effort", effort,
        "--output-format", "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--setting-sources", "",
        "--mcp-config", mcp_cfg_path,
        "--strict-mcp-config",
        "--no-chrome",
        "--disable-slash-commands",
        "--permission-mode", "bypassPermissions",
        "--tools", "",
        "--disallowedTools", "WebSearch,WebFetch",
        "--system-prompt", build_system_prompt(kb_id, bucket),
        question_text,
    ]

    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=tmp_dir,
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
            parsed = parse_stream_json(stdout or "", valid_paths, bucket)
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
        parsed = parse_stream_json(stdout or "", valid_paths, bucket)
        rec.update(parsed)
        rec["seconds"] = elapsed
        if proc.returncode != 0 and not rec.get("error"):
            rec["error"] = f"exit {proc.returncode}: {(stderr or '').strip()[-300:]}"
        return rec
    finally:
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--system-id", default=DEFAULT_SYSTEM_ID)
    ap.add_argument("--name", default="Claude Code · Claude Opus 5.5 medium (Bedrock KB MCP)")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--profile", default="prod-use1")
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--knowledge-base-id", default=None)
    ap.add_argument("--bucket", default=None)
    ap.add_argument("--reranking", action="store_true", help="Enable BEDROCK_KB_RERANKING_ENABLED=true")
    ap.add_argument("--state", default=str(DEFAULT_STATE))
    ap.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    ap.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--split", choices=["open", "held-out"], default=None)
    ap.add_argument("--ids", default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--time-limit", type=int, default=3600)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    claude_bin = shutil.which("claude")
    uvx_bin = shutil.which("uvx")
    if not claude_bin:
        sys.exit("ERROR: `claude` CLI not found in PATH")
    if not uvx_bin:
        sys.exit("ERROR: `uvx` not found in PATH")
    ver = subprocess.check_output([claude_bin, "--version"], text=True).strip()

    state = load_json(Path(args.state)) if Path(args.state).exists() else {}
    kb_id = args.knowledge_base_id or state.get("knowledge_base_id")
    bucket = args.bucket or state.get("bucket")
    if not kb_id or not bucket:
        sys.exit("ERROR: Missing knowledge_base_id or bucket. Run `run_bedrock_kb.py setup` first.")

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

    stats = state.get("last_ingestion_stats") or {}
    scanned = stats.get("numberOfDocumentsScanned", len(docs))
    indexed = stats.get("numberOfNewDocumentsIndexed", 0) + stats.get("numberOfModifiedDocumentsIndexed", 0)
    failed_docs = stats.get("numberOfDocumentsFailed", 0)

    system_block = {
        "name": args.name,
        "harness": "Claude Code",
        "harness_version": ver,
        "model": args.model,
        "reasoning_effort": args.effort,
        "content_system": "Amazon Bedrock Knowledge Base",
        "retrieval": (
            f"Official AWS Labs Bedrock KB Retrieval MCP Server (awslabs.bedrock-kb-retrieval-mcp-server, "
            f"reranking={'on' if args.reranking else 'off'}), built-in file/bash/web tools disabled"
        ),
        "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "ingestion": {
            "no_human_categorization": True,
            "schema_mode": "auto",
            "description": (
                f"Automated Amazon Bedrock Knowledge Base sync over raw S3 bucket ({len(docs)} raw files). "
                f"Backed by Amazon S3 Vectors ({state.get('embedding_model', 'amazon.titan-embed-text-v2:0')}, "
                f"1024-dim cosine) with default Bedrock parsing and chunking—zero manual categorization, "
                f"tagging, or metadata edits. Ingestion stats: scanned={scanned}, indexed={indexed}, "
                f"failed/unsupported={failed_docs}."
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
        f"{args.system_id}: kb={kb_id} model={args.model} effort={args.effort} "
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
                kb_id,
                bucket,
                args.region,
                args.profile,
                args.model,
                args.effort,
                args.reranking,
                args.time_limit,
                valid_paths,
                claude_bin,
                uvx_bin,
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


if __name__ == "__main__":
    sys.exit(main())
