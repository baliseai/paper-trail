#!/usr/bin/env python3
"""Paper Trail v2.1 Baseline 3: Amazon Bedrock Knowledge Bases (S3 Vectors) + Claude Opus 5.5 (medium).

Strict benchmark rules:
- Raw-only S3 ingestion: points a Bedrock Knowledge Base directly at the raw 9,832-file
  S3 bucket (`s3://<bucket>/`) using Amazon S3 Vectors + Titan Text Embeddings V2 (1024-dim)
  and Bedrock's default automatic parsing/chunking. Zero manual categorization, tagging,
  or metadata edits. Any unsupported file formats (e.g. .tif/.jpg scans) are left to
  Bedrock KB's native ingestion behavior and disclosed from exact ingestion job counts.
- Model & harness: Bedrock Converse API with Claude Opus 5.5 (`global.anthropic.claude-opus-5-5`,
  adaptive thinking, medium effort) given a single `knowledge_base_search` tool backed by
  `bedrock-agent-runtime.retrieve` (up to 50 chunks per query), web search off, 3,600 s
  hard cap per question, resumable checkpoints, exact token/tool/turn telemetry.

Usage:
    # 1. Provision S3 Vectors index, IAM role, Bedrock KB, and S3 data source:
    python scripts/baselines/run_bedrock_kb.py setup \
        --bucket balise-paper-trail-v21-raw --profile prod-use1 --region us-east-1

    # 2. Trigger & poll Bedrock KB ingestion from S3:
    python scripts/baselines/run_bedrock_kb.py ingest --profile prod-use1 --region us-east-1

    # 3. Qualify on the 25 open questions first:
    python scripts/baselines/run_bedrock_kb.py run --profile prod-use1 --split open --workers 4

    # 4. Run all 150 questions (resumes from checkpoint):
    python scripts/baselines/run_bedrock_kb.py run --profile prod-use1 --workers 4
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUESTIONS = ROOT / "docs" / "data" / "questions.json"
DEFAULT_DOCUMENTS = ROOT / "docs" / "data" / "documents.json"
DEFAULT_STATE = ROOT / "runs" / "bedrock-kb-state.json"
DEFAULT_OUT_DIR = ROOT / "runs"
DEFAULT_SYSTEM_ID = "bedrock-kb-claude-opus-5.5-medium-v21"

REFERENCE_DATE = "23 November 2026"
DEFAULT_EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
DEFAULT_EMBEDDING_DIM = 1024
DEFAULT_MODEL_ID = "arn:aws:bedrock:us-east-1:381492301031:inference-profile/global.anthropic.claude-opus-5-5"

SYSTEM_PROMPT = (
    f"Treat today as {REFERENCE_DATE}. "
    "You are answering questions strictly from an enterprise NASA document library indexed in "
    "Amazon Bedrock Knowledge Bases, accessed exclusively via the `knowledge_base_search` tool. "
    "Web search is disabled; do not use outside knowledge or assumptions beyond the retrieved documents. "
    "Issue multiple focused `knowledge_base_search` queries (using varied keywords, document numbers, "
    "partner names, or folder terms) when needed to gather complete evidence before answering. "
    "Cite the exact library paths returned by the tool (e.g., `Agreements/Active/HQ/...pdf`). "
    "If the required information cannot be found in the library after searching, clearly state that "
    "rather than guessing."
)

TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "knowledge_base_search",
                "description": (
                    "Search the Amazon Bedrock Knowledge Base containing the NASA document library "
                    "and return the top matching text chunks with their S3 library path and score."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Natural-language or keyword search query.",
                            },
                            "num_results": {
                                "type": "integer",
                                "description": "Number of chunks to return (1 to 50, default 25).",
                                "minimum": 1,
                                "maximum": 50,
                            },
                        },
                        "required": ["query"],
                    }
                },
            }
        }
    ]
}


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        return load_json(state_path)
    return {}


def boto_session(profile: str | None, region: str):
    import boto3
    return boto3.Session(profile_name=profile, region_name=region)


def ensure_iam_role(iam, account_id: str, region: str, role_name: str, raw_bucket: str, vec_bucket_arn: str, embed_model: str) -> str:
    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": "bedrock.amazonaws.com"},
                "Action": "sts:AssumeRole",
                "Condition": {
                    "StringEquals": {"aws:SourceAccount": account_id},
                    "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock:{region}:{account_id}:knowledge-base/*"},
                },
            }
        ],
    }

    try:
        role = iam.get_role(RoleName=role_name)["Role"]
        role_arn = role["Arn"]
        print(f"Reusing IAM role: {role_arn}")
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="Bedrock Knowledge Base service role for Paper Trail v2.1 raw S3 corpus",
        )["Role"]
        role_arn = role["Arn"]
        print(f"Created IAM role: {role_arn}")

    inline_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "S3RawCorpusReadOnly",
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:ListBucket"],
                "Resource": [f"arn:aws:s3:::{raw_bucket}", f"arn:aws:s3:::{raw_bucket}/*"],
            },
            {
                "Sid": "BedrockEmbeddingModel",
                "Effect": "Allow",
                "Action": ["bedrock:InvokeModel"],
                "Resource": [f"arn:aws:bedrock:{region}::foundation-model/{embed_model}"],
            },
            {
                "Sid": "S3VectorsAccess",
                "Effect": "Allow",
                "Action": [
                    "s3vectors:CreateIndex",
                    "s3vectors:DeleteIndex",
                    "s3vectors:GetIndex",
                    "s3vectors:ListIndexes",
                    "s3vectors:PutVectors",
                    "s3vectors:GetVectors",
                    "s3vectors:DeleteVectors",
                    "s3vectors:QueryVectors",
                    "s3vectors:ListVectors",
                ],
                "Resource": [vec_bucket_arn, f"{vec_bucket_arn}/*"],
            },
        ],
    }
    iam.put_role_policy(
        RoleName=role_name,
        PolicyName="PaperTrailBedrockKBAccess",
        PolicyDocument=json.dumps(inline_policy),
    )
    return role_arn


def cmd_setup(args) -> int:
    sess = boto_session(args.profile, args.region)
    sts = sess.client("sts")
    account_id = sts.get_caller_identity()["Account"]
    iam = sess.client("iam")
    s3v = sess.client("s3vectors")
    ba = sess.client("bedrock-agent")

    state_path = Path(args.state)
    state = load_state(state_path)
    state["bucket"] = args.bucket
    state["region"] = args.region
    state["embedding_model"] = args.embedding_model

    # 1. Create S3 Vector bucket + vector index
    vec_bucket = args.vector_bucket
    vec_index = args.vector_index
    try:
        vb = s3v.get_vector_bucket(vectorBucketName=vec_bucket)["vectorBucket"]
        vec_bucket_arn = vb["vectorBucketArn"]
        print(f"Reusing S3 vector bucket: {vec_bucket_arn}")
    except s3v.exceptions.NotFoundException:
        s3v.create_vector_bucket(vectorBucketName=vec_bucket)
        vb = s3v.get_vector_bucket(vectorBucketName=vec_bucket)["vectorBucket"]
        vec_bucket_arn = vb["vectorBucketArn"]
        print(f"Created S3 vector bucket: {vec_bucket_arn}")

    try:
        idx = s3v.get_index(vectorBucketName=vec_bucket, indexName=vec_index)["index"]
        vec_index_arn = idx["indexArn"]
        print(f"Reusing S3 vector index: {vec_index_arn}")
    except s3v.exceptions.NotFoundException:
        s3v.create_index(
            vectorBucketName=vec_bucket,
            indexName=vec_index,
            dataType="float32",
            dimension=DEFAULT_EMBEDDING_DIM,
            distanceMetric="cosine",
            metadataConfiguration={
                "nonFilterableMetadataKeys": ["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]
            },
        )
        idx = s3v.get_index(vectorBucketName=vec_bucket, indexName=vec_index)["index"]
        vec_index_arn = idx["indexArn"]
        print(f"Created S3 vector index: {vec_index_arn}")

    state["vector_bucket"] = vec_bucket
    state["vector_bucket_arn"] = vec_bucket_arn
    state["vector_index"] = vec_index
    state["vector_index_arn"] = vec_index_arn

    # 2. Ensure IAM role
    role_arn = ensure_iam_role(
        iam, account_id, args.region, args.role_name, args.bucket, vec_bucket_arn, args.embedding_model
    )
    state["role_arn"] = role_arn
    atomic_write_json(state_path, state)

    # 3. Create or reuse Bedrock Knowledge Base
    kb_id = state.get("knowledge_base_id")
    if not kb_id:
        for summary in ba.list_knowledge_bases().get("knowledgeBaseSummaries", []):
            if summary["name"] == args.kb_name:
                kb_id = summary["knowledgeBaseId"]
                print(f"Reusing existing Knowledge Base: {kb_id} ({args.kb_name})")
                break

    if not kb_id:
        print("Waiting 10s for IAM role propagation...")
        time.sleep(10)
        embed_arn = f"arn:aws:bedrock:{args.region}::foundation-model/{args.embedding_model}"
        last_err = None
        for attempt in range(5):
            try:
                resp = ba.create_knowledge_base(
                    name=args.kb_name,
                    description="Paper Trail v2.1 raw 9,832-file NASA corpus (S3 Vectors, auto default ingestion)",
                    roleArn=role_arn,
                    knowledgeBaseConfiguration={
                        "type": "VECTOR",
                        "vectorKnowledgeBaseConfiguration": {
                            "embeddingModelArn": embed_arn,
                            "embeddingModelConfiguration": {
                                "bedrockEmbeddingModelConfiguration": {
                                    "dimensions": DEFAULT_EMBEDDING_DIM,
                                    "embeddingDataType": "FLOAT32",
                                }
                            },
                        },
                    },
                    storageConfiguration={
                        "type": "S3_VECTORS",
                        "s3VectorsConfiguration": {
                            "vectorBucketArn": vec_bucket_arn,
                            "indexArn": vec_index_arn,
                        },
                    },
                )
                kb_id = resp["knowledgeBase"]["knowledgeBaseId"]
                print(f"Created Knowledge Base: {kb_id}")
                break
            except Exception as e:
                last_err = e
                print(f"  Attempt {attempt + 1} failed ({e}); retrying in 8s...", flush=True)
                time.sleep(8)
        else:
            raise last_err

    # Wait until KB is ACTIVE
    for _ in range(30):
        kb = ba.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
        if kb["status"] == "ACTIVE":
            break
        if kb["status"] == "FAILED":
            sys.exit(f"ERROR: Knowledge Base FAILED: {kb.get('failureReasons')}")
        time.sleep(3)

    state["knowledge_base_id"] = kb_id
    state["knowledge_base_name"] = args.kb_name

    # 4. Create or reuse S3 Data Source
    ds_id = state.get("data_source_id")
    if not ds_id:
        for ds in ba.list_data_sources(knowledgeBaseId=kb_id).get("dataSourceSummaries", []):
            if ds["name"] == args.ds_name:
                ds_id = ds["dataSourceId"]
                print(f"Reusing existing Data Source: {ds_id}")
                break

    if not ds_id:
        ds_resp = ba.create_data_source(
            knowledgeBaseId=kb_id,
            name=args.ds_name,
            description=f"Raw NASA corpus in s3://{args.bucket}/ (default chunking, zero manual categorization)",
            dataSourceConfiguration={
                "type": "S3",
                "s3Configuration": {
                    "bucketArn": f"arn:aws:s3:::{args.bucket}",
                },
            },
        )
        ds_id = ds_resp["dataSource"]["dataSourceId"]
        print(f"Created Data Source: {ds_id}")

    state["data_source_id"] = ds_id
    state["setup_at"] = datetime.now(timezone.utc).isoformat()
    atomic_write_json(state_path, state)
    print("Setup complete:", json.dumps(state, indent=2))
    return 0


def cmd_ingest(args) -> int:
    sess = boto_session(args.profile, args.region)
    ba = sess.client("bedrock-agent")
    state_path = Path(args.state)
    state = load_state(state_path)
    kb_id = state.get("knowledge_base_id")
    ds_id = state.get("data_source_id")
    if not kb_id or not ds_id:
        sys.exit("ERROR: Run `setup` first.")

    # Check if an ingestion job is already in progress
    job_id = None
    jobs = ba.list_ingestion_jobs(knowledgeBaseId=kb_id, dataSourceId=ds_id, maxResults=10).get("ingestionJobSummaries", [])
    for j in jobs:
        if j["status"] in ("STARTING", "IN_PROGRESS"):
            job_id = j["ingestionJobId"]
            print(f"Resuming polling of active ingestion job: {job_id} ({j['status']})", flush=True)
            break

    if not job_id:
        resp = ba.start_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=ds_id)
        job_id = resp["ingestionJob"]["ingestionJobId"]
        print(f"Started Bedrock KB ingestion job: {job_id}", flush=True)

    state["last_ingestion_job_id"] = job_id
    atomic_write_json(state_path, state)

    while True:
        job = ba.get_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=ds_id, ingestionJobId=job_id)["ingestionJob"]
        st = job["status"]
        stats = job.get("statistics") or {}
        print(
            f"  [{datetime.now(timezone.utc).strftime('%H:%M:%S')}] status={st} "
            f"scanned={stats.get('numberOfDocumentsScanned', 0)} "
            f"indexed={stats.get('numberOfNewDocumentsIndexed', 0)} "
            f"modified={stats.get('numberOfModifiedDocumentsIndexed', 0)} "
            f"failed={stats.get('numberOfDocumentsFailed', 0)}",
            flush=True,
        )
        state["last_ingestion_status"] = st
        state["last_ingestion_stats"] = stats
        if job.get("failureReasons"):
            state["last_ingestion_failures"] = job["failureReasons"][:20]
        atomic_write_json(state_path, state)
        if st in ("COMPLETE", "FAILED", "STOPPED"):
            break
        time.sleep(args.poll_seconds)

    print("Final ingestion job status:", st)
    return 0 if st == "COMPLETE" else 1


def cmd_status(args) -> int:
    sess = boto_session(args.profile, args.region)
    ba = sess.client("bedrock-agent")
    state = load_state(Path(args.state))
    kb_id = state.get("knowledge_base_id")
    ds_id = state.get("data_source_id")
    if not kb_id or not ds_id:
        print("No Bedrock KB in state.")
        return 1
    kb = ba.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
    jobs = ba.list_ingestion_jobs(knowledgeBaseId=kb_id, dataSourceId=ds_id, maxResults=5).get("ingestionJobSummaries", [])
    print(json.dumps({
        "knowledge_base_id": kb_id,
        "status": kb["status"],
        "data_source_id": ds_id,
        "recent_jobs": [
            {
                "job_id": j["ingestionJobId"],
                "status": j["status"],
                "stats": j.get("statistics"),
            }
            for j in jobs
        ],
    }, indent=2, default=str))
    return 0


def s3_uri_to_rel_path(uri: str, bucket: str) -> str | None:
    prefix = f"s3://{bucket}/"
    if uri and uri.startswith(prefix):
        return uri[len(prefix):]
    return None


def run_one_question(
    q: dict,
    profile: str | None,
    region: str,
    kb_id: str,
    bucket: str,
    model_id: str,
    effort: str,
    max_turns: int,
    default_num_results: int,
    time_limit: int,
    valid_paths: set[str],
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
        "tool_calls": 0,
        "llm_calls": 0,
        "hit_time_limit": False,
    }

    from botocore.config import Config
    sess = boto_session(profile, region)
    br = sess.client("bedrock-runtime", config=Config(read_timeout=300, retries={"max_attempts": 5, "mode": "adaptive"}))
    bar = sess.client("bedrock-agent-runtime", config=Config(read_timeout=120, retries={"max_attempts": 5, "mode": "adaptive"}))

    messages = [{"role": "user", "content": [{"text": question_text}]}]
    system_blocks = [{"text": SYSTEM_PROMPT}, {"cachePoint": {"type": "default"}}]
    tool_cfg = {
        "tools": TOOL_CONFIG["tools"] + [{"cachePoint": {"type": "default"}}]
    }
    extra_fields = {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}

    tot_in = 0
    tot_cached = 0
    tot_out = 0
    tool_calls = 0
    llm_calls = 0
    retrieved_paths: set[str] = set()
    final_answer = ""

    t0 = time.monotonic()
    try:
        for turn in range(max_turns):
            elapsed = time.monotonic() - t0
            if elapsed >= time_limit:
                rec["hit_time_limit"] = True
                break

            resp = br.converse(
                modelId=model_id,
                system=system_blocks,
                messages=messages,
                toolConfig=tool_cfg,
                additionalModelRequestFields=extra_fields,
                inferenceConfig={"maxTokens": 16384},
            )
            llm_calls += 1
            usage = resp.get("usage") or {}
            fresh_in = int(usage.get("inputTokens") or 0) + int(usage.get("cacheWriteInputTokens") or 0)
            cached_in = int(usage.get("cacheReadInputTokens") or 0)
            tot_in += fresh_in + cached_in
            tot_cached += cached_in
            tot_out += int(usage.get("outputTokens") or 0)

            msg = resp["output"]["message"]
            messages.append(msg)
            stop_reason = resp.get("stopReason")

            if stop_reason != "tool_use":
                text_parts = [b["text"] for b in msg.get("content", []) if isinstance(b, dict) and "text" in b]
                final_answer = "\n".join(text_parts).strip()
                break

            # Execute requested knowledge_base_search tool calls
            tool_results = []
            for block in msg.get("content", []):
                if not isinstance(block, dict) or "toolUse" not in block:
                    continue
                tu = block["toolUse"]
                tuid = tu["toolUseId"]
                tname = tu["name"]
                tinput = tu.get("input") or {}
                tool_calls += 1

                if tname != "knowledge_base_search":
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tuid,
                            "status": "error",
                            "content": [{"text": f"Unknown tool: {tname}"}],
                        }
                    })
                    continue

                query_str = str(tinput.get("query") or "").strip()
                num_res = int(tinput.get("num_results") or default_num_results)
                num_res = max(1, min(50, num_res))
                try:
                    ret = bar.retrieve(
                        knowledgeBaseId=kb_id,
                        retrievalQuery={"text": query_str},
                        retrievalConfiguration={
                            "vectorSearchConfiguration": {
                                "numberOfResults": num_res,
                            }
                        },
                    )
                    chunks = []
                    for r in ret.get("retrievalResults") or []:
                        uri = ((r.get("location") or {}).get("s3Location") or {}).get("uri", "")
                        rel = s3_uri_to_rel_path(uri, bucket)
                        if rel and rel in valid_paths:
                            retrieved_paths.add(rel)
                        txt = ((r.get("content") or {}).get("text") or "").strip()
                        chunks.append({
                            "path": rel or uri,
                            "score": round(float(r.get("score") or 0.0), 4),
                            "text": txt[:2500],
                        })
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tuid,
                            "content": [{"json": {"query": query_str, "count": len(chunks), "results": chunks}}],
                        }
                    })
                except Exception as e:
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tuid,
                            "status": "error",
                            "content": [{"text": f"Retrieve error: {str(e)[:300]}"}],
                        }
                    })

            if not tool_results:
                text_parts = [b["text"] for b in msg.get("content", []) if isinstance(b, dict) and "text" in b]
                final_answer = "\n".join(text_parts).strip()
                break

            # Add cachePoint on the latest user tool-result turn to cache conversation prefix
            if turn >= 1:
                tool_results.append({"cachePoint": {"type": "default"}})
            messages.append({"role": "user", "content": tool_results})

        else:
            # Reached max_turns: request final synthesis without tools
            messages.append({
                "role": "user",
                "content": [{"text": "You have reached the search step limit. Provide your final answer now based on the evidence retrieved so far."}],
            })
            resp = br.converse(
                modelId=model_id,
                system=system_blocks,
                messages=messages,
                additionalModelRequestFields=extra_fields,
                inferenceConfig={"maxTokens": 16384},
            )
            llm_calls += 1
            usage = resp.get("usage") or {}
            fresh_in = int(usage.get("inputTokens") or 0) + int(usage.get("cacheWriteInputTokens") or 0)
            cached_in = int(usage.get("cacheReadInputTokens") or 0)
            tot_in += fresh_in + cached_in
            tot_cached += cached_in
            tot_out += int(usage.get("outputTokens") or 0)
            msg = resp["output"]["message"]
            text_parts = [b["text"] for b in msg.get("content", []) if isinstance(b, dict) and "text" in b]
            final_answer = "\n".join(text_parts).strip()

    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"

    elapsed = round(time.monotonic() - t0, 1)
    if elapsed > time_limit:
        rec["hit_time_limit"] = True

    cited = {p for p in valid_paths if p in final_answer}
    sources = sorted(cited or retrieved_paths)

    rec.update({
        "answer": final_answer,
        "sources": sources,
        "seconds": elapsed,
        "input_tokens": tot_in if llm_calls > 0 else None,
        "cached_input_tokens": tot_cached if llm_calls > 0 else None,
        "output_tokens": tot_out if llm_calls > 0 else None,
        "tool_calls": tool_calls,
        "llm_calls": llm_calls,
    })
    return rec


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
    state = load_state(Path(args.state))
    kb_id = args.knowledge_base_id or state.get("knowledge_base_id")
    bucket = args.bucket or state.get("bucket")
    if not kb_id or not bucket:
        sys.exit("ERROR: Missing knowledge_base_id or bucket. Run `setup` and `ingest` first.")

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
        "harness": "Amazon Bedrock Converse + KB Retrieve",
        "harness_version": "Bedrock Knowledge Bases (S3 Vectors) + Converse API",
        "model": "claude-opus-5-5",
        "reasoning_effort": args.effort,
        "content_system": "Amazon Bedrock Knowledge Base",
        "retrieval": (
            f"Multi-query Bedrock KB Retrieve tool (S3 Vectors, {state.get('embedding_model', DEFAULT_EMBEDDING_MODEL)}, "
            f"up to 50 chunks/query, max {args.max_turns} turns, web search off)"
        ),
        "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "ingestion": {
            "no_human_categorization": True,
            "schema_mode": "auto",
            "description": (
                f"Automated Amazon Bedrock Knowledge Base sync over raw S3 bucket ({len(docs)} raw files). "
                f"Backed by Amazon S3 Vectors ({DEFAULT_EMBEDDING_MODEL}, {DEFAULT_EMBEDDING_DIM}-dim cosine) "
                f"with default Bedrock parsing and chunking—zero manual categorization, tagging, or metadata edits. "
                f"Ingestion stats: scanned={scanned}, indexed={indexed}, failed/unsupported={failed_docs}."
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
        f"{args.system_id}: kb={kb_id} model=claude-opus-5-5 effort={args.effort} "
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
                args.profile,
                args.region,
                kb_id,
                bucket,
                args.model_id,
                args.effort,
                args.max_turns,
                args.num_results,
                args.time_limit,
                valid_paths,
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

    p_setup = sub.add_parser("setup", help="Provision S3 Vectors, IAM role, Bedrock KB, and S3 data source")
    p_setup.add_argument("--bucket", default="balise-paper-trail-v21-raw")
    p_setup.add_argument("--vector-bucket", default="balise-paper-trail-v21-vectors")
    p_setup.add_argument("--vector-index", default="paper-trail-v21-idx")
    p_setup.add_argument("--role-name", default="PaperTrailBedrockKBRole")
    p_setup.add_argument("--kb-name", default="paper-trail-v21-raw-kb")
    p_setup.add_argument("--ds-name", default="paper-trail-v21-s3-raw")
    p_setup.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    p_setup.add_argument("--profile", default="prod-use1")
    p_setup.add_argument("--region", default="us-east-1")
    p_setup.add_argument("--state", default=str(DEFAULT_STATE))
    p_setup.set_defaults(func=cmd_setup)

    p_ing = sub.add_parser("ingest", help="Start and poll Bedrock KB ingestion job")
    p_ing.add_argument("--profile", default="prod-use1")
    p_ing.add_argument("--region", default="us-east-1")
    p_ing.add_argument("--state", default=str(DEFAULT_STATE))
    p_ing.add_argument("--poll-seconds", type=int, default=20)
    p_ing.set_defaults(func=cmd_ingest)

    p_st = sub.add_parser("status", help="Inspect Bedrock KB and ingestion job status")
    p_st.add_argument("--profile", default="prod-use1")
    p_st.add_argument("--region", default="us-east-1")
    p_st.add_argument("--state", default=str(DEFAULT_STATE))
    p_st.set_defaults(func=cmd_status)

    p_run = sub.add_parser("run", help="Run Paper Trail questions against Bedrock KB")
    p_run.add_argument("--system-id", default=DEFAULT_SYSTEM_ID)
    p_run.add_argument("--name", default="Amazon Bedrock KB (S3 Vectors) · Claude Opus 5.5 medium")
    p_run.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    p_run.add_argument("--effort", default="medium")
    p_run.add_argument("--max-turns", type=int, default=25)
    p_run.add_argument("--num-results", type=int, default=25)
    p_run.add_argument("--knowledge-base-id", default=None)
    p_run.add_argument("--bucket", default=None)
    p_run.add_argument("--profile", default="prod-use1")
    p_run.add_argument("--region", default="us-east-1")
    p_run.add_argument("--state", default=str(DEFAULT_STATE))
    p_run.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    p_run.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    p_run.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_run.add_argument("--split", choices=["open", "held-out"], default=None)
    p_run.add_argument("--ids", default=None)
    p_run.add_argument("--workers", type=int, default=4)
    p_run.add_argument("--time-limit", type=int, default=3600)
    p_run.add_argument("--force", action="store_true")
    p_run.set_defaults(func=cmd_run)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
