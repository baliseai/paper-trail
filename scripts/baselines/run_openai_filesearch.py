#!/usr/bin/env python3
"""Paper Trail v2.1 Baseline 1: OpenAI Responses API `file_search` (GPT 6.2 Sol, medium effort).

Strict benchmark rules:
- Raw-only ingestion (Option B): uploads the 9,664 natively supported files from the 9,832-file
  NASA corpus (9,663 PDFs + 1 HTML uploaded with .html extension). The 168 unsupported raster
  scans (.jpg / .tif in `Old shared drive/misc tiffs/`) are intentionally skipped to reflect
  native OpenAI `file_search` limits and disclosed in `system.ingestion.description`.
- Zero manual categorization, tagging, or metadata edits: only raw path attributes
  (`path`, `folder`, `subfolder`) are attached to each vector store file.
- Verbatim questions from `docs/data/questions.json` (typos included), reference date anchored
  to 23 November 2026, web search disabled, 3,600 s per-question cap, resumable checkpoints.

Usage:
    # 1. Ingest the raw corpus into an OpenAI Vector Store (resumable, batches of 500):
    python scripts/baselines/run_openai_filesearch.py ingest --library ./library

    # 2. Check vector store indexing status:
    python scripts/baselines/run_openai_filesearch.py status

    # 3. Qualify on the 25 open questions first:
    python scripts/baselines/run_openai_filesearch.py run --split open --workers 4

    # 4. Run all 150 questions (resumes from open split checkpoint):
    python scripts/baselines/run_openai_filesearch.py run --workers 4
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUESTIONS = ROOT / "docs" / "data" / "questions.json"
DEFAULT_DOCUMENTS = ROOT / "docs" / "data" / "documents.json"
DEFAULT_LIBRARY = ROOT / "library"
DEFAULT_STATE = ROOT / "runs" / "openai-filesearch-state.json"
DEFAULT_OUT_DIR = ROOT / "runs"
DEFAULT_SYSTEM_ID = "openai-filesearch-gpt-6.2-sol-medium-v21"

REFERENCE_DATE = "23 November 2026"
SUPPORTED_EXTS = {".pdf", ".htm", ".html"}
BATCH_SIZE = 500
MAX_ATTR_LEN = 512

SYSTEM_INSTRUCTIONS = (
    f"Treat today as {REFERENCE_DATE}. "
    "You are answering questions strictly from the attached NASA document library using the file_search tool. "
    "Web search is disabled; do not use outside knowledge or assumptions beyond the library. "
    "Search thoroughly across relevant folders and documents before concluding. "
    "Cite the exact document filenames or library paths you relied on. "
    "If the required information cannot be found in the library after searching, state that clearly rather than guessing."
)


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def get_client():
    load_dotenv(ROOT / ".env")
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("ERROR: OPENAI_API_KEY is not set in environment or .env")
    from openai import OpenAI
    return OpenAI(max_retries=5)


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        return load_json(state_path)
    return {
        "vector_store_id": None,
        "vector_store_name": None,
        "created_at": None,
        "uploaded_files": {},   # rel_path -> {file_id, bytes, ext, folder, subfolder, upload_name}
        "attached_paths": [],   # list of rel_path attached to vector store
        "skipped_unsupported": [],  # list of rel_path skipped (e.g. .jpg, .tif)
        "failed_uploads": {},   # rel_path -> error
    }


def upload_one_file(client, library_dir: Path, doc: dict) -> tuple[str, dict]:
    rel_path = doc["path"]
    local_path = library_dir / rel_path
    if not local_path.exists():
        raise FileNotFoundError(f"Missing local file: {local_path}")
    ext = local_path.suffix.lower()
    # OpenAI file_search accepts .html; rename .htm upload filename to .html while preserving raw `path` attribute.
    upload_name = local_path.name + "l" if ext == ".htm" else local_path.name
    with local_path.open("rb") as fh:
        fobj = client.files.create(file=(upload_name, fh), purpose="assistants")
    return rel_path, {
        "file_id": fobj.id,
        "bytes": local_path.stat().st_size,
        "ext": ext,
        "folder": (doc.get("folder") or "")[:MAX_ATTR_LEN],
        "subfolder": (doc.get("subfolder") or "")[:MAX_ATTR_LEN],
        "upload_name": upload_name,
    }


def cmd_ingest(args) -> int:
    client = get_client()
    docs = load_json(Path(args.documents))
    library_dir = Path(args.library)
    state_path = Path(args.state)
    state = load_state(state_path)

    supported = []
    skipped = []
    for d in docs:
        ext = Path(d["path"]).suffix.lower()
        if ext in SUPPORTED_EXTS:
            supported.append(d)
        else:
            skipped.append(d["path"])

    state["skipped_unsupported"] = sorted(skipped)
    print(f"Manifest: {len(docs)} total | {len(supported)} supported (.pdf/.htm) | {len(skipped)} skipped unsupported")

    # Verify supported files exist locally before starting uploads
    missing = [d["path"] for d in supported if not (library_dir / d["path"]).exists()]
    if missing:
        if args.skip_missing:
            missing_set = set(missing)
            supported = [d for d in supported if d["path"] not in missing_set]
            print(f"Skipping {len(missing)} not-yet-downloaded files; processing {len(supported)} present files.")
        else:
            print(f"ERROR: {len(missing)} supported files missing in {library_dir} (first 5: {missing[:5]})", file=sys.stderr)
            return 1

    # 1. Create or reuse vector store
    if not state.get("vector_store_id"):
        vs_name = args.vs_name
        vs = client.vector_stores.create(
            name=vs_name,
            metadata={"benchmark": "paper-trail-v2.1", "ingestion_mode": "auto-raw-option-b"},
        )
        state["vector_store_id"] = vs.id
        state["vector_store_name"] = vs_name
        state["created_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(state_path, state)
        print(f"Created Vector Store: {vs.id} ({vs_name})")
    else:
        print(f"Reusing Vector Store: {state['vector_store_id']} ({state.get('vector_store_name')})")

    # 2. Upload raw files to /v1/files (resumable, multi-threaded)
    uploaded: dict = state["uploaded_files"]
    todo_upload = [d for d in supported if d["path"] not in uploaded]
    print(f"Files API upload: {len(uploaded)}/{len(supported)} already uploaded, {len(todo_upload)} remaining.")

    state_lock = threading.Lock()
    done_count = len(uploaded)
    save_counter = 0

    if todo_upload:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.upload_workers) as pool:
            futs = {pool.submit(upload_one_file, client, library_dir, d): d for d in todo_upload}
            for fut in concurrent.futures.as_completed(futs):
                doc = futs[fut]
                rel_path = doc["path"]
                try:
                    p, meta = fut.result()
                    with state_lock:
                        uploaded[p] = meta
                        state["failed_uploads"].pop(p, None)
                        done_count += 1
                        save_counter += 1
                        if save_counter % 50 == 0 or done_count == len(supported):
                            atomic_write_json(state_path, state)
                        if done_count % 100 == 0 or done_count == len(supported):
                            print(f"  uploaded {done_count}/{len(supported)} (failed={len(state['failed_uploads'])})", flush=True)
                except Exception as e:
                    with state_lock:
                        state["failed_uploads"][rel_path] = str(e)[:300]
                        atomic_write_json(state_path, state)
                    print(f"  WARN upload failed {rel_path}: {e}", file=sys.stderr, flush=True)

        atomic_write_json(state_path, state)

    if state["failed_uploads"]:
        print(f"WARNING: {len(state['failed_uploads'])} file(s) failed to upload; rerun `ingest` to retry.")

    if args.upload_only:
        print(f"Upload-only mode done: {len(uploaded)} files uploaded to /v1/files.")
        return 0

    # 3. Attach uploaded files to vector store in batches of 500 with raw path attributes
    attached_set = set(state.get("attached_paths") or [])
    to_attach = [d for d in supported if d["path"] in uploaded and d["path"] not in attached_set]
    print(f"Vector Store batches: {len(attached_set)}/{len(uploaded)} already attached, {len(to_attach)} remaining.")

    vs_id = state["vector_store_id"]
    for i in range(0, len(to_attach), BATCH_SIZE):
        chunk = to_attach[i : i + BATCH_SIZE]
        files_payload = []
        for d in chunk:
            rel_path = d["path"]
            meta = uploaded[rel_path]
            files_payload.append({
                "file_id": meta["file_id"],
                "attributes": {
                    "path": rel_path[:MAX_ATTR_LEN],
                    "folder": meta["folder"],
                    "subfolder": meta["subfolder"],
                },
            })
        batch_num = i // BATCH_SIZE + 1
        total_batches = (len(to_attach) + BATCH_SIZE - 1) // BATCH_SIZE
        print(f"  Submitting batch {batch_num}/{total_batches} ({len(files_payload)} files)...", flush=True)
        batch = client.vector_stores.file_batches.create_and_poll(
            vector_store_id=vs_id,
            files=files_payload,
            poll_interval_ms=3000,
        )
        fc = batch.file_counts
        print(
            f"  Batch {batch_num}/{total_batches} status={batch.status} "
            f"(completed={fc.completed}, failed={fc.failed}, cancelled={fc.cancelled}, in_progress={fc.in_progress})",
            flush=True,
        )
        for d in chunk:
            attached_set.add(d["path"])
        state["attached_paths"] = sorted(attached_set)
        atomic_write_json(state_path, state)

    vs = client.vector_stores.retrieve(vs_id)
    print(
        f"Vector Store {vs.id} final status={vs.status} usage_bytes={vs.usage_bytes} "
        f"counts=(total={vs.file_counts.total}, completed={vs.file_counts.completed}, "
        f"failed={vs.file_counts.failed}, in_progress={vs.file_counts.in_progress})"
    )
    return 0


def cmd_status(args) -> int:
    client = get_client()
    state = load_state(Path(args.state))
    vs_id = args.vector_store_id or state.get("vector_store_id")
    if not vs_id:
        print("No vector_store_id found in state.", file=sys.stderr)
        return 1
    vs = client.vector_stores.retrieve(vs_id)
    print(json.dumps({
        "vector_store_id": vs.id,
        "name": vs.name,
        "status": vs.status,
        "usage_bytes": vs.usage_bytes,
        "file_counts": {
            "total": vs.file_counts.total,
            "completed": vs.file_counts.completed,
            "in_progress": vs.file_counts.in_progress,
            "failed": vs.file_counts.failed,
            "cancelled": vs.file_counts.cancelled,
        },
        "state_uploaded": len(state.get("uploaded_files") or {}),
        "state_attached": len(state.get("attached_paths") or {}),
        "state_skipped_unsupported": len(state.get("skipped_unsupported") or []),
        "state_failed_uploads": len(state.get("failed_uploads") or {}),
    }, indent=2))
    return 0


def extract_response_details(resp, file_id_to_path: dict[str, str], valid_paths: set[str]) -> dict:
    answer = (getattr(resp, "output_text", None) or "").strip()
    sources: list[str] = []
    seen_src: set[str] = set()

    def add_src(p: str | None):
        if p and p in valid_paths and p not in seen_src:
            seen_src.add(p)
            sources.append(p)

    tool_calls = 0
    reasoning_items = 0
    message_items = 0

    for item in getattr(resp, "output", None) or []:
        itype = getattr(item, "type", None)
        if itype == "file_search_call":
            tool_calls += 1
            for r in getattr(item, "results", None) or []:
                fid = getattr(r, "file_id", None)
                attrs = getattr(r, "attributes", None) or {}
                add_src(attrs.get("path") or file_id_to_path.get(fid))
        elif itype == "reasoning":
            reasoning_items += 1
        elif itype == "message":
            message_items += 1
            for part in getattr(item, "content", None) or []:
                for ann in getattr(part, "annotations", None) or []:
                    if getattr(ann, "type", None) == "file_citation":
                        fid = getattr(ann, "file_id", None)
                        add_src(file_id_to_path.get(fid))
                if not answer and getattr(part, "type", None) == "output_text":
                    txt = getattr(part, "text", None)
                    if txt:
                        answer = txt.strip()

    # Fallback: pick up any exact manifest paths cited verbatim in the answer text
    for p in valid_paths:
        if p in answer:
            add_src(p)

    usage = getattr(resp, "usage", None)
    input_tokens = getattr(usage, "input_tokens", None) if usage else None
    output_tokens = getattr(usage, "output_tokens", None) if usage else None
    in_det = getattr(usage, "input_tokens_details", None) if usage else None
    cached_tokens = getattr(in_det, "cached_tokens", None) if in_det else None

    # In the Responses API, hosted file_search executes inside a single response call;
    # count each tool invocation + final message turn as steps.
    llm_calls = max(1, tool_calls + max(1, message_items))

    return {
        "answer": answer,
        "sources": sources,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "tool_calls": tool_calls,
        "llm_calls": llm_calls,
        "response_id": getattr(resp, "id", None),
        "status": getattr(resp, "status", None),
    }


def run_one_question(
    client,
    q: dict,
    vs_id: str,
    model: str,
    effort: str,
    max_num_results: int,
    time_limit: int,
    file_id_to_path: dict[str, str],
    valid_paths: set[str],
    use_background: bool = True,
) -> dict:
    qid = q["id"]
    question_text = q["question"]  # exact verbatim question, typos included
    t0 = time.monotonic()

    base_rec = {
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

    kwargs = {
        "model": model,
        "instructions": SYSTEM_INSTRUCTIONS,
        "input": question_text,
        "reasoning": {"effort": effort},
        "tools": [
            {
                "type": "file_search",
                "vector_store_ids": [vs_id],
                "max_num_results": max_num_results,
            }
        ],
        "include": ["file_search_call.results"],
    }

    try:
        if use_background:
            resp = client.responses.create(**kwargs, background=True, store=True)
            resp_id = resp.id
            while resp.status in ("queued", "in_progress"):
                elapsed = time.monotonic() - t0
                if elapsed >= time_limit:
                    try:
                        client.responses.cancel(resp_id)
                    except Exception:
                        pass
                    base_rec["seconds"] = round(elapsed, 1)
                    base_rec["hit_time_limit"] = True
                    base_rec["response_id"] = resp_id
                    return base_rec
                time.sleep(3)
                resp = client.responses.retrieve(resp_id, include=["file_search_call.results"])
        else:
            resp = client.responses.create(**kwargs, store=False, timeout=time_limit)
    except Exception as e:
        elapsed = time.monotonic() - t0
        base_rec["seconds"] = round(elapsed, 1)
        if elapsed >= time_limit:
            base_rec["hit_time_limit"] = True
        base_rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        return base_rec

    elapsed = round(time.monotonic() - t0, 1)
    if getattr(resp, "status", None) not in ("completed", "incomplete"):
        err = getattr(resp, "error", None)
        base_rec["seconds"] = elapsed
        base_rec["response_id"] = getattr(resp, "id", None)
        base_rec["error"] = f"status={resp.status}: {err}"
        return base_rec

    details = extract_response_details(resp, file_id_to_path, valid_paths)
    base_rec.update(details)
    base_rec["seconds"] = elapsed
    if elapsed > time_limit:
        base_rec["hit_time_limit"] = True
    return base_rec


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
    client = get_client()
    state = load_state(Path(args.state))
    vs_id = args.vector_store_id or state.get("vector_store_id")
    if not vs_id:
        sys.exit("ERROR: No vector_store_id found. Run `ingest` first or pass --vector-store-id.")

    docs = load_json(Path(args.documents))
    valid_paths = {d["path"] for d in docs}
    file_id_to_path = {
        meta["file_id"]: rel_path
        for rel_path, meta in (state.get("uploaded_files") or {}).items()
        if isinstance(meta, dict) and meta.get("file_id")
    }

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

    n_uploaded = len(state.get("uploaded_files") or {})
    n_skipped = len(state.get("skipped_unsupported") or [])

    system_block = {
        "name": args.name,
        "harness": "OpenAI Responses API",
        "harness_version": "Responses API file_search (openai-python 3.60.0)",
        "model": args.model,
        "reasoning_effort": args.effort,
        "content_system": "OpenAI Vector Store",
        "retrieval": f"OpenAI Responses API file_search tool (max_num_results={args.max_num_results}, web search off)",
        "run_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "ingestion": {
            "no_human_categorization": True,
            "schema_mode": "auto",
            "description": (
                f"Automated raw upload via OpenAI /v1/files and /v1/vector_stores/{{id}}/file_batches (batches of {BATCH_SIZE}, "
                f"default auto chunking). {n_uploaded} of {len(docs)} corpus files uploaded (9,663 raw PDFs + 1 HTML uploaded "
                f"with .html suffix); {n_skipped} raster scan files (.jpg/.tif in Old shared drive/misc tiffs/) were skipped "
                f"because OpenAI Vector Store file_search does not natively support image formats. Only raw path attributes "
                f"(path, folder, subfolder) were attached—zero manual categorization, tagging, or metadata edits."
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
        f"{args.system_id}: model={args.model} effort={args.effort} vs={vs_id} "
        f"| {finished}/{total} done, {len(todo)} to run (workers={args.workers})",
        flush=True,
    )
    save_checkpoint()

    lock = threading.Lock()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(
                run_one_question,
                client,
                q,
                vs_id,
                args.model,
                args.effort,
                args.max_num_results,
                args.time_limit,
                file_id_to_path,
                valid_paths,
                not args.sync,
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
            toks = f"in={rec.get('input_tokens')} cached={rec.get('cached_input_tokens')} out={rec.get('output_tokens')} tools={rec.get('tool_calls')}"
            err = f"  {rec['error']}" if rec.get("error") else ""
            print(f"[{finished:3d}/{total}] {rec['id']:4s} {state_lbl:7s} {rec.get('seconds') or 0:6.1f}s  {toks}{err}", flush=True)

    failed = sum(1 for q in selected if records.get(q["id"], {}).get("error"))
    timeouts = sum(1 for q in selected if records.get(q["id"], {}).get("hit_time_limit"))
    print(f"Wrote {out_path} ({timeouts} timeouts, {failed} errors).")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Upload raw supported files to OpenAI Files + Vector Store")
    p_ing.add_argument("--library", default=str(DEFAULT_LIBRARY))
    p_ing.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    p_ing.add_argument("--state", default=str(DEFAULT_STATE))
    p_ing.add_argument("--vs-name", default="paper-trail-v2.1-raw-corpus")
    p_ing.add_argument("--upload-workers", type=int, default=12)
    p_ing.add_argument("--skip-missing", action="store_true", help="Upload only files currently present on disk")
    p_ing.add_argument("--upload-only", action="store_true", help="Stop after uploading to /v1/files (attach later)")
    p_ing.set_defaults(func=cmd_ingest)

    p_st = sub.add_parser("status", help="Inspect Vector Store indexing status")
    p_st.add_argument("--state", default=str(DEFAULT_STATE))
    p_st.add_argument("--vector-store-id", default=None)
    p_st.set_defaults(func=cmd_status)

    p_run = sub.add_parser("run", help="Run Paper Trail questions against the Vector Store")
    p_run.add_argument("--system-id", default=DEFAULT_SYSTEM_ID)
    p_run.add_argument("--name", default="OpenAI Responses API file_search · GPT 6.2 Sol medium")
    p_run.add_argument("--model", default="gpt-6.2-sol")
    p_run.add_argument("--effort", default="medium")
    p_run.add_argument("--max-num-results", type=int, default=50)
    p_run.add_argument("--vector-store-id", default=None)
    p_run.add_argument("--state", default=str(DEFAULT_STATE))
    p_run.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    p_run.add_argument("--documents", default=str(DEFAULT_DOCUMENTS))
    p_run.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_run.add_argument("--split", choices=["open", "held-out"], default=None)
    p_run.add_argument("--ids", default=None)
    p_run.add_argument("--workers", type=int, default=4)
    p_run.add_argument("--time-limit", type=int, default=3600)
    p_run.add_argument("--sync", action="store_true", help="Use synchronous create() instead of background=True")
    p_run.add_argument("--force", action="store_true", help="Re-run even if already answered")
    p_run.set_defaults(func=cmd_run)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
