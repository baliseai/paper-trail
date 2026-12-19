#!/usr/bin/env python3
"""Paper Trail v2.1 Baseline: Claude Code (`claude -p`) + Official AWS Context MCP Server.

Strict benchmark rules:
- Connects `claude -p` (`claude-opus-5-5`, medium effort) exclusively to the official
  AWS Context MCP server (`uvx mcp-proxy-for-aws https://context-mcp.<region>.api.aws/mcp`,
  write/curation tools explicitly disallowed) over an AWS Context graph built on an Amazon
  Bedrock Managed Knowledge Base synced from the raw 9,832-file S3 bucket
  (`s3://<your-raw-bucket>`, image extraction enabled, auto-induced ontology from
  20 evenly-spaced unfiltered sample PDFs, zero manual categorization).
- Built-in shell/file/web tools are completely disabled (`--tools ""` +
  `--disallowedTools WebSearch,WebFetch` + `--strict-mcp-config`), so Claude relies 100%
  on the official AWS Context MCP tools (`AgenticRetrieve`, `SearchAgentContext`,
  `TraverseAgentContext`, etc.).
- Fresh isolated temp dir per question (wiped immediately), 3,600 s hard cap, resumable
  checkpoints, exact token/tool/turn telemetry.

Usage:
    # 1. Wait for Managed KB ingestion & finish creating the AWS Context graph:
    uv run --with boto3 python3 scripts/baselines/run_claude_code_aws_context_mcp.py finish-setup

    # 2. Check provisioning status:
    uv run --with boto3 python3 scripts/baselines/run_claude_code_aws_context_mcp.py status

    # 3. Qualify on the 25 open questions first:
    python3 scripts/baselines/run_claude_code_aws_context_mcp.py run --split open --workers 2

    # 4. Run all 150 questions (resumes from checkpoint):
    python3 scripts/baselines/run_claude_code_aws_context_mcp.py run --workers 2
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
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUESTIONS = ROOT / "docs" / "data" / "questions.json"
DEFAULT_DOCUMENTS = ROOT / "docs" / "data" / "documents.json"
DEFAULT_STATE = ROOT / "runs" / "aws-context-state.json"
DEFAULT_OUT_DIR = ROOT / "runs"
DEFAULT_SYSTEM_ID = "claude-code-opus-5.5-medium-aws-context-mcp-v21"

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


def build_system_prompt(agent_context_id: str, bucket: str) -> str:
    return (
        f"Treat today as {REFERENCE_DATE}. "
        "You are answering a benchmark question strictly from an enterprise NASA document library "
        f"indexed in AWS Context (`agentContextId`: `{agent_context_id}`, source bucket `s3://{bucket}/`), "
        "accessed exclusively through the official AWS Context MCP server tools.\n"
        "Rules:\n"
        "1. Answer ONLY from evidence retrieved via the AWS Context MCP tools "
        f"(always pass `agentContextId`: `{agent_context_id}`). Do NOT use outside knowledge or web search.\n"
        "2. Use the available AWS Context retrieval, graph search, and traversal tools thoroughly — "
        "issue multiple targeted queries or traversals when counting, listing, reconciling across folders, "
        "or verifying clauses and dates.\n"
        "3. Cite the exact library paths from retrieved documents/URIs when available (strip `s3://"
        f"{bucket}/`, e.g., `Agreements/Active/HQ/...pdf`).\n"
        "4. If after thorough searching the answer cannot be found in AWS Context, clearly state that "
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
            raw = unquote(json.dumps(ev))
            if s3_prefix in raw or bucket in raw or ".pdf" in raw or ".html" in raw:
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
    agent_context_id: str,
    mcp_server_url: str,
    bucket: str,
    region: str,
    profile: str,
    model: str,
    effort: str,
    time_limit: int,
    valid_paths: set[str],
    claude_bin: str,
    uvx_bin: str,
) -> dict:
    qid = q["id"]
    question_text = q["question"]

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

    tmp_dir = tempfile.mkdtemp(prefix=f"pt-awsctx-{qid}-")
    mcp_cfg_path = os.path.join(tmp_dir, "mcp.json")
    mcp_cfg = {
        "mcpServers": {
            "aws-context": {
                "command": uvx_bin,
                "args": [
                    "mcp-proxy-for-aws",
                    "--profile", profile,
                    "--region", region,
                    "--tool-timeout", "360",
                    "--disable-telemetry",
                    mcp_server_url,
                ],
            }
        }
    }
    with open(mcp_cfg_path, "w", encoding="utf-8") as f:
        json.dump(mcp_cfg, f)

    disallowed_tools = ",".join([
        "WebSearch",
        "WebFetch",
        "mcp__aws-context__context___AcceptCurationProposal",
        "mcp__aws-context__context___RejectCurationProposal",
        "mcp__aws-context__context___CreateChangeSet",
        "mcp__aws-context__context___UpdateChangeSet",
        "mcp__aws-context__context___PutTrace",
    ])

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
        "--disallowedTools", disallowed_tools,
        "--system-prompt", build_system_prompt(agent_context_id, bucket),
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


def cmd_status(args) -> int:
    import boto3

    st = load_json(Path(args.state))
    sess = boto3.Session(profile_name=args.profile, region_name=args.region)
    ba = sess.client("bedrock-agent")
    ctx = sess.client("context")

    if st.get("managed_kb_id") and st.get("managed_ds_id") and st.get("managed_ingestion_job_id"):
        job = ba.get_ingestion_job(
            knowledgeBaseId=st["managed_kb_id"],
            dataSourceId=st["managed_ds_id"],
            ingestionJobId=st["managed_ingestion_job_id"],
        )["ingestionJob"]
        print("Managed KB ingestion:", job["status"], json.dumps(job.get("statistics", {})))
        if job.get("failureReasons"):
            print("  failures:", job["failureReasons"][:3])

    if st.get("ontology_id"):
        ont = ctx.get_ontology(ontologyId=st["ontology_id"])
        print("Ontology:", ont["id"], ont.get("status"), "v" + str(ont.get("version")))

    if st.get("connection_id"):
        conn = ctx.get_connection(connectionId=st["connection_id"])
        print("Connection:", conn["id"], conn.get("status"), conn.get("failure"))

    if st.get("agent_context_id"):
        ac = ctx.get_agent_context(agentContextId=st["agent_context_id"])
        print("AgentContext:", ac["id"], ac.get("status"), "mcpServerUrl:", ac.get("mcpServerUrl"))
    return 0


def cmd_finish_setup(args) -> int:
    import boto3
    from botocore.exceptions import ClientError

    state_path = Path(args.state)
    st = load_json(state_path)
    sess = boto3.Session(profile_name=args.profile, region_name=args.region)
    ba = sess.client("bedrock-agent")
    ctx = sess.client("context")

    # 1. Wait for Managed KB ingestion to finish
    while True:
        job = ba.get_ingestion_job(
            knowledgeBaseId=st["managed_kb_id"],
            dataSourceId=st["managed_ds_id"],
            ingestionJobId=st["managed_ingestion_job_id"],
        )["ingestionJob"]
        status = job["status"]
        stats = job.get("statistics") or {}
        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] Managed KB ingestion: {status} "
            f"scanned={stats.get('numberOfDocumentsScanned')} indexed={stats.get('numberOfNewDocumentsIndexed')} "
            f"failed={stats.get('numberOfDocumentsFailed')} skipped={stats.get('numberOfDocumentsSkipped')}",
            flush=True,
        )
        st["managed_ingestion_status"] = status
        st["managed_ingestion_stats"] = stats
        if job.get("failureReasons"):
            st["managed_ingestion_failures"] = job["failureReasons"][:20]
        atomic_write_json(state_path, st)
        if status in ("COMPLETE", "FAILED", "STOPPED"):
            break
        time.sleep(args.poll_seconds)

    if st["managed_ingestion_status"] != "COMPLETE":
        print("ERROR: Managed KB ingestion did not complete cleanly.", file=sys.stderr)
        return 1

    # 2. Ensure ontology is ready (publish via CreateOntology if CreateAgentContext rejects DRAFT)
    ont_id = st.get("published_ontology_id") or st.get("ontology_id")
    if not ont_id:
        ind = ctx.get_ontology_induction(ontologyInductionId=st["ontology_induction_id"])
        ont_id = ind.get("ontologyId")
        st["ontology_id"] = ont_id
        atomic_write_json(state_path, st)

    # 3. Create or reuse Agent Context
    existing = ctx.list_agent_contexts().get("items", [])
    ac = next((x for x in existing if x.get("name") == "paper-trail-v21-context"), None)
    if ac:
        ac_id = ac["id"]
        print("Reusing AgentContext:", ac_id, ac.get("status"), flush=True)
    else:
        def _create_ac(use_ont_id: str):
            return ctx.create_agent_context(
                name="paper-trail-v21-context",
                description="Paper Trail v2.1 9,832-file NASA corpus on AWS Context (Managed KB + auto-induced ontology).",
                connectionMappings=[
                    {
                        "connectionId": st["connection_id"],
                        "ontologyMappings": [{"ontologyId": use_ont_id}],
                        "extractionDepth": "STANDARD",
                        "type": "BEDROCK_KNOWLEDGE_BASE",
                    }
                ],
                entityResolutionConfig={"status": "ENABLED"},
            )

        try:
            ac_resp = _create_ac(ont_id)
        except ClientError as exc:
            msg = str(exc)
            print(f"CreateAgentContext with {ont_id} failed ({msg}); publishing ontology via CreateOntology...", flush=True)
            ont_full = ctx.get_ontology(ontologyId=ont_id, sourceFormat="TURTLE")
            pub_resp = ctx.create_ontology(
                name="paper-trail-v21-auto-pub",
                description="Published auto-induced ontology for Paper Trail v2.1.",
                sourceFormat="TURTLE",
                source=ont_full["source"],
            )
            ont_id = pub_resp["id"]
            st["published_ontology_id"] = ont_id
            atomic_write_json(state_path, st)
            print("Created published ontology:", ont_id, "issues:", pub_resp.get("validationIssues"), flush=True)
            ac_resp = _create_ac(ont_id)

        ac_id = ac_resp["id"]
        print("Created AgentContext:", ac_id, ac_resp.get("status"), "mcpServerUrl:", ac_resp.get("mcpServerUrl"), flush=True)

    st["agent_context_id"] = ac_id
    atomic_write_json(state_path, st)

    # 4. Wait for AgentContext -> ACTIVE
    while True:
        ac_info = ctx.get_agent_context(agentContextId=ac_id)
        st["agent_context_status"] = ac_info.get("status")
        st["mcp_server_url"] = ac_info.get("mcpServerUrl")
        atomic_write_json(state_path, st)
        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] AgentContext {ac_id}: {ac_info.get('status')} "
            f"mcpServerUrl={ac_info.get('mcpServerUrl')}",
            flush=True,
        )
        if ac_info.get("status") in ("ACTIVE", "FAILED"):
            break
        time.sleep(args.poll_seconds)

    return 0 if st.get("agent_context_status") == "ACTIVE" else 1


def cmd_wait_extraction(args) -> int:
    import boto3

    state_path = Path(args.state)
    st = load_json(state_path)
    ac_id = args.agent_context_id or st.get("agent_context_id")
    if not ac_id:
        sys.exit("ERROR: Missing agent_context_id.")

    sess = boto3.Session(profile_name=args.profile, region_name=args.region)
    ctx = sess.client("context")

    def full_count() -> tuple[int, str | None, str | None]:
        cnt = 0
        tok = None
        newest_id = None
        newest_ts = None
        while True:
            kw = {"agentContextId": ac_id, "status": "PUBLISHED", "maxResults": 100}
            if tok:
                kw["nextToken"] = tok
            r = ctx.list_change_sets(**kw)
            items = r.get("items", [])
            if newest_id is None and items:
                newest_id = items[0].get("id")
                newest_ts = str(items[0].get("updatedAt"))
            cnt += sum(1 for it in items if it.get("generatedBy") == "DATA_SOURCE_EXTRACTION")
            tok = r.get("nextToken")
            if not tok:
                break
        return cnt, newest_id, newest_ts

    def delta_count(prev_newest_id: str | None) -> tuple[int, str | None, str | None]:
        if not prev_newest_id:
            return full_count()
        added = 0
        tok = None
        new_head = None
        new_ts = None
        found = False
        while True:
            kw = {"agentContextId": ac_id, "status": "PUBLISHED", "maxResults": 100}
            if tok:
                kw["nextToken"] = tok
            r = ctx.list_change_sets(**kw)
            items = r.get("items", [])
            if new_head is None and items:
                new_head = items[0].get("id")
                new_ts = str(items[0].get("updatedAt"))
            for it in items:
                if it.get("id") == prev_newest_id:
                    found = True
                    break
                if it.get("generatedBy") == "DATA_SOURCE_EXTRACTION":
                    added += 1
            if found or not r.get("nextToken"):
                break
            tok = r.get("nextToken")
        return added, new_head, new_ts

    target = (st.get("managed_ingestion_stats") or {}).get("numberOfNewDocumentsIndexed") or 9825
    total, head_id, head_ts = full_count()
    t_start = time.monotonic()
    start_total = total
    last_change_t = time.monotonic()
    print(
        f"[{datetime.now().strftime('%H:%M:%S')}] Graph extraction: {total}/{target} docs extracted "
        f"(latest={head_ts})",
        flush=True,
    )
    st["graph_extraction_docs"] = total
    st["graph_extraction_latest_at"] = head_ts
    atomic_write_json(state_path, st)

    while True:
        time.sleep(args.poll_seconds)
        added, new_head, new_ts = delta_count(head_id)
        if added > 0 or new_head != head_id:
            total += added
            head_id = new_head
            head_ts = new_ts
            last_change_t = time.monotonic()
        idle = time.monotonic() - last_change_t
        elapsed_min = max((time.monotonic() - t_start) / 60.0, 0.01)
        rate = (total - start_total) / elapsed_min
        eta_str = f"~{(target - total) / rate:.0f}m" if rate > 1 and total < target else "settling"
        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] Graph extraction: {total}/{target} docs "
            f"(+{added}, rate={rate:.1f}/min, eta={eta_str}, idle={idle:.0f}s)",
            flush=True,
        )
        st["graph_extraction_docs"] = total
        st["graph_extraction_latest_at"] = head_ts
        atomic_write_json(state_path, st)

        if idle >= args.idle_seconds:
            # Verify exact final count once before returning
            exact, head_id, head_ts = full_count()
            st["graph_extraction_docs"] = exact
            st["graph_extraction_latest_at"] = head_ts
            st["graph_extraction_complete"] = True
            atomic_write_json(state_path, st)
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] Graph extraction SETTLED at {exact}/{target} docs "
                f"(idle {idle:.0f}s >= {args.idle_seconds}s).",
                flush=True,
            )
            return 0


def cmd_run(args) -> int:
    claude_bin = shutil.which("claude")
    uvx_bin = shutil.which("uvx")
    if not claude_bin:
        sys.exit("ERROR: `claude` CLI not found in PATH")
    if not uvx_bin:
        sys.exit("ERROR: `uvx` not found in PATH")
    ver = subprocess.check_output([claude_bin, "--version"], text=True).strip()

    state = load_json(Path(args.state)) if Path(args.state).exists() else {}
    agent_context_id = args.agent_context_id or state.get("agent_context_id")
    mcp_server_url = args.mcp_server_url or state.get("mcp_server_url") or f"https://context-mcp.{args.region}.api.aws/mcp"
    bucket = args.bucket or state.get("bucket")
    if not agent_context_id or not mcp_server_url or not bucket:
        sys.exit("ERROR: Missing agent_context_id, mcp_server_url, or bucket. Run `finish-setup` first.")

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

    stats = state.get("managed_ingestion_stats") or {}
    scanned = stats.get("numberOfDocumentsScanned", len(docs))
    indexed = stats.get("numberOfNewDocumentsIndexed", 0) + stats.get("numberOfModifiedDocumentsIndexed", 0)
    failed_docs = stats.get("numberOfDocumentsFailed", 0)
    skipped_docs = stats.get("numberOfDocumentsSkipped", 0)
    graph_docs = state.get("graph_extraction_docs")
    graph_note = f", graph_extracted={graph_docs}" if graph_docs else ""

    system_block = {
        "name": args.name,
        "harness": "Claude Code",
        "harness_version": ver,
        "model": args.model,
        "reasoning_effort": args.effort,
        "content_system": "AWS Context",
        "retrieval": (
            "Official AWS Context MCP server (mcp-proxy-for-aws -> context-mcp.<region>.api.aws/mcp, "
            "all read/retrieval tools including AgenticRetrieve, SearchAgentContext, TraverseAgentContext, "
            "and RetrieveKnowledgeBase; write/curation tools and built-in file/bash/web tools disabled)"
        ),
        "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "ingestion": {
            "no_human_categorization": True,
            "schema_mode": "auto",
            "description": (
                f"Amazon Bedrock Managed Knowledge Base synced over raw S3 bucket ({len(docs)} raw files, "
                f"imageExtractionStatus=ENABLED; scanned={scanned}, indexed={indexed}, failed={failed_docs}, "
                f"skipped={skipped_docs}{graph_note}), connected to AWS Context (extractionDepth=STANDARD, "
                f"entityResolution=ENABLED) with an ontology auto-induced via StartOntologyInduction from "
                f"20 evenly-spaced unfiltered raw PDFs (4 per top-level folder, zero benchmark questions consulted)."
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
        f"{args.system_id}: ctx={agent_context_id} model={args.model} effort={args.effort} "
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
                agent_context_id,
                mcp_server_url,
                bucket,
                args.region,
                args.profile,
                args.model,
                args.effort,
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
            toks = (
                f"in={rec.get('input_tokens')} cached={rec.get('cached_input_tokens')} "
                f"out={rec.get('output_tokens')} tools={rec.get('tool_calls')} turns={rec.get('llm_calls')}"
            )
            err = f"  {rec['error']}" if rec.get("error") else ""
            print(f"[{finished:3d}/{total}] {rec['id']:4s} {state_lbl:7s} {rec.get('seconds') or 0:6.1f}s  {toks}{err}", flush=True)

    failed = sum(1 for q in selected if records.get(q["id"], {}).get("error"))
    timeouts = sum(1 for q in selected if records.get(q["id"], {}).get("hit_time_limit"))
    print(f"Wrote {out_path} ({timeouts} timeouts, {failed} errors).")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, fn in [("status", cmd_status), ("finish-setup", cmd_finish_setup), ("wait-extraction", cmd_wait_extraction)]:
        p = sub.add_parser(name)
        p.add_argument("--profile", default=os.environ.get("AWS_PROFILE", "default"))
        p.add_argument("--region", default="us-east-1")
        p.add_argument("--state", default=str(DEFAULT_STATE))
        if name in ("finish-setup", "wait-extraction"):
            p.add_argument("--poll-seconds", type=int, default=60 if name == "wait-extraction" else 30)
        if name == "wait-extraction":
            p.add_argument("--agent-context-id", default=None)
            p.add_argument("--idle-seconds", type=int, default=300)
        p.set_defaults(func=fn)

    p_run = sub.add_parser("run")
    p_run.add_argument("--system-id", default=DEFAULT_SYSTEM_ID)
    p_run.add_argument("--name", default="Claude Code · Claude Opus 5.5 medium (AWS Context MCP)")
    p_run.add_argument("--model", default="claude-opus-5-5")
    p_run.add_argument("--effort", default="medium")
    p_run.add_argument("--profile", default=os.environ.get("AWS_PROFILE", "default"))
    p_run.add_argument("--region", default="us-east-1")
    p_run.add_argument("--agent-context-id", default=None)
    p_run.add_argument("--mcp-server-url", default=None)
    p_run.add_argument("--bucket", default=None)
    p_run.add_argument("--state", default=str(DEFAULT_STATE))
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
