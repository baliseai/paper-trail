#!/usr/bin/env python3
"""Build the public v2.1 leaderboard data from the rubric grades.

Reads, from the private grading repository (default ../paper-trail-private):
  grades/<system-id>.rubric.public.json    aggregate scores of one system
  grades/<system-id>.rubric.private.json   per-question grades (used here only to count, never copied)
  runs/<system-id>.json                    the run (times, tokens); ./runs/ in this repository is read too

Writes, in this repository:
  docs/data/leaderboard.json   one row per shown system: scores, kinds, latency, tokens, run conditions
  docs/data/tokens.json        per Vertesia agent model: token means per question (fresh / cached / output)
  docs/data/questions.json     `solved_by` refreshed for the 25 open questions, removed from the held-out ones
  README.md, huggingface/README.md
                               the leaderboard table between <!-- leaderboard:start --> and <!-- leaderboard:end -->

Public output only: no answers, rubrics, judge reasons, run ids, model identifiers of the serving cloud, or
per-question grades of held-out questions. Every public field is built here from numbers, never copied from the
input files, and the output is scanned before anything is written (see FORBIDDEN).

Safe to rerun. A system whose run or rubric grade file is missing, or whose grade file holds fewer graded answers
than its run, is skipped with a warning. For a partial assistant checkpoint, a complete matching rubric result
can reuse the run metrics of its previously published row.

  python3 scripts/publish_v2_leaderboard.py --studio-suffix v21h
  python3 scripts/publish_v2_leaderboard.py --studio-suffix v21r4 --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRIVATE = ROOT.parent / "paper-trail-private"

KINDS = {"1": "Find a document or a fact", "2": "Read a clause", "3": "Count, list or total",
         "4": "Across libraries", "5": "Find, then act"}

# Models that have no effort setting: the row says "default effort".
NO_EFFORT_MODELS = {"muse-wonder-1.0", "muse-spark-1.3"}

# Vertesia agent rows: model key (as in the system id) -> display name. Order is the token chart's family order.
STUDIO_MODELS = [
    ("claude-opus-5.6", "Claude Opus 5.6"),
    ("claude-opus-5.5", "Claude Opus 5.5"),
    ("claude-fable-5.2", "Claude Fable 5.2"),
    ("claude-sonnet-5.5", "Claude Sonnet 5.5"),
    ("claude-haiku-5.5", "Claude Haiku 5.5"),
    ("gemini-4-neon", "Gemini 4 Neon"),
    ("gemini-helium", "Gemini Helium"),
    ("gemini-4-carbon", "Gemini 4 Carbon"),
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen"),
    ("gpt-6.2-sol", "GPT 6.2 Sol"),
    ("gpt-6.2-astra", "GPT 6.2 Astra"),
    ("gpt-6.3-astra", "GPT 6.3 Astra"),
    ("gpt-5.6-sol", "GPT 5.6 Sol"),
    ("muse-wonder-1.0", "Muse Wonder 1.0"),
    ("muse-spark-1.3", "Muse Spark 1.3"),
    ("muse-glimmer-1.5", "Muse Glimmer 1.5"),
    ("grok-4.7", "Grok 4.7"),
    ("mistral-large-4.0", "Mistral Large 4.0"),
    ("mistral-5-flash", "Mistral 5 Flash"),
    ("kimi-k3", "Kimi K3"),
    ("qwen4-max", "Qwen 4 Max"),
    ("qwen4-35b-a3b", "Qwen4 35B-A3B"),
    ("glm-5.3", "GLM 5.3"),
    ("glm-5.4", "GLM 5.4"),
    ("deepseek-v4.1-flash", "DeepSeek V4.1 Flash"),
    ("amazon-ergo-1.0", "Amazon Ergo 1.0"),
    ("minimax-m4", "MiniMax M4"),
]
# Additional reasoning-effort variants for models also tested above medium effort.
STUDIO_EXTRA_EFFORTS = [
    ("glm-5.4", "GLM 5.4", "high"),
    ("qwen4-35b-a3b", "Qwen4 35B-A3B", "high"),
    ("muse-glimmer-1.5", "Muse Glimmer 1.5", "high"),
]
STUDIO_TIME_LIMIT_S = 3600
ASSISTANT_TIME_LIMIT_S = 600
MAX_RERUNS = 9  # stated on the page for the Claude.ai and ChatGPT rows

ALONE_SP = "SharePoint"
WITH_IDX = "SharePoint + Vertesia index"
STUDIO_HARNESS = "Vertesia Agent System"
# Display names for the three layers of a row. `content_system` keeps its values for the published data's readers;
# the page and the README tables show `harness_short` and `context_layer`.
HARNESS_SHORT = {"Gemini Business": "Gemini Business", STUDIO_HARNESS: "Vertesia agent", "Claude.ai": "Claude.ai", "ChatGPT": "ChatGPT",
                 "Microsoft 365 Copilot Chat": "Copilot Chat", "Microsoft 365 Copilot Cowork": "Copilot Cowork",
                 "OpenAI Responses API": "OpenAI Responses API", "Claude Code": "Claude Code",
                 "Mastra": "Mastra"}
CONTEXT_LAYER = {"Google Drive": "Google Drive search", "Vertesia": "Vertesia context layer", ALONE_SP: "SharePoint search",
                 WITH_IDX: "SharePoint search + Vertesia context layer",
                 "OpenAI Vector Store": "OpenAI Vector Store",
                 "Amazon Bedrock Knowledge Base": "Bedrock Knowledge Base",
                 "AWS Context": "AWS Context",
                 "Amazon S3": "Amazon S3 (raw files)",
                 "Pinecone Serverless": "Pinecone Serverless",
                 "Mastra Workspace + Pinecone": "Mastra Workspace + Pinecone"}
RERUN_NOTE = ("{n} of the 150 answers are second attempts: the first had read an output file an earlier run left in "
              "the library, or stopped at a connector sign-in.")

# Assistant rows. `expect` holds stated facts checked against the data; `conditions` may name row fields in braces.
ASSISTANTS = [
    dict(run="gemini-business-neon-drive-v21", id="gemini-drive", name="Gemini Business with Google Drive",
         harness_label="Gemini Business", harness_detail="Fresh browser chat per question, web search off",
         model_label="Gemini 4 Neon", model_detail="Browser default (no effort selector)", reasoning_effort=None,
         content_system="Google Drive", retrieval="Native Google Drive connector",
         conditions="The prompt named the benchmark shared drive. Google Drive was the sole enabled source. "
                    "Browser timing includes the delay until the saved response was observed. "
                    "The ranked score and latency metrics cover first attempts."),
    dict(run="claude-opus-5.5-medium-vertesia-v21", id="claude-vertesia", name="Claude.ai + Vertesia",
         harness_label="Claude.ai", harness_detail="Project chat, web search off",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system=WITH_IDX, retrieval="Microsoft 365 connector + Vertesia connector"),
    dict(run="claude-opus-5.5-medium-sharepoint-v21", id="claude-alone", name="Claude.ai alone",
         harness_label="Claude.ai", harness_detail="Project chat, web search off",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system=ALONE_SP, retrieval="Microsoft 365 connector (SharePoint search, open files)"),
    dict(run="chatgpt-6.2-medium-vertesia-v21", id="chatgpt-vertesia", name="ChatGPT + Vertesia",
         harness_label="ChatGPT", harness_detail="Project chat, web search off",
         model_label="GPT 6.2", model_detail="medium (“6.2 Medium”)", reasoning_effort="medium",
         content_system=WITH_IDX, retrieval="SharePoint connector + Vertesia app"),
    dict(run="chatgpt-6.2-medium-sharepoint-v21", id="chatgpt-alone", name="ChatGPT alone",
         harness_label="ChatGPT", harness_detail="Project chat, web search off",
         model_label="GPT 6.2", model_detail="medium (“6.2 Medium”)", reasoning_effort="medium",
         content_system=ALONE_SP, retrieval="SharePoint connector"),
    dict(run="copilot-chat-vertesia-v21", id="copilot-chat-vertesia", name="Microsoft 365 Copilot Chat + Vertesia",
         harness_label="Microsoft 365 Copilot Chat", harness_detail="Temporary chat, Work IQ on, web search off",
         model_label="Auto", model_detail="Copilot picks the model", reasoning_effort=None,
         content_system=WITH_IDX, retrieval="Work IQ search + Vertesia search skill, attached by hand in each chat",
         conditions="The Vertesia search skill was attached by hand in every chat; without it Copilot did not call "
                    "Vertesia. Copilot used Vertesia in 133 of the 150 answers."),
    dict(run="copilot-chat-alone-v21", id="copilot-chat-alone", name="Microsoft 365 Copilot Chat alone",
         harness_label="Microsoft 365 Copilot Chat", harness_detail="Temporary chat, Work IQ on, web search off",
         model_label="Auto", model_detail="Copilot picks the model", reasoning_effort=None,
         content_system=ALONE_SP, retrieval="Work IQ / SharePoint search (built in)"),
    dict(run="copilot-cowork-vertesia-v21", id="copilot-cowork-vertesia",
         name="Microsoft 365 Copilot Cowork + Vertesia",
         harness_label="Microsoft 365 Copilot Cowork", harness_detail="Work IQ on, web search off",
         model_label="Auto", model_detail="Copilot picks the model", reasoning_effort=None,
         content_system=WITH_IDX, retrieval="Work IQ search + Vertesia plugin",
         conditions="Copilot used Vertesia in 140 of the 150 answers."),
    dict(run="copilot-cowork-alone-v21", id="copilot-cowork-alone", name="Microsoft 365 Copilot Cowork alone",
         harness_label="Microsoft 365 Copilot Cowork", harness_detail="Work IQ on, web search off, Vertesia plugin off",
         model_label="Auto", model_detail="Copilot picks the model", reasoning_effort=None,
         content_system=ALONE_SP, retrieval="Work IQ / SharePoint search (built in)",
         conditions="Its file search found nothing on 112 of the 150 questions, and it gave no answer to them. "
                    "The rubric counts {no_answer} of them as no answer: an answer that also states something "
                    "the rubric checks (for example that a document does not exist) is graded on that. Two "
                    "answers ran past 600 seconds (724 and 858) and were kept.",
         expect={"over_limit": 2}),
]

# Non-Vertesia API / CLI baselines (uniform 3,600 s limit, exact token reporting, test_method="API").
BASELINES = [
    dict(run="openai-filesearch-gpt-6.2-sol-medium-v21", id="openai-filesearch-gpt-6.2-sol-medium",
         name="OpenAI Responses API file_search · GPT 6.2 Sol medium",
         harness_label="OpenAI Responses API",
         harness_detail="Responses API with hosted file_search tool, web search off",
         model_label="GPT 6.2 Sol", model_detail="medium effort", reasoning_effort="medium",
         content_system="OpenAI Vector Store",
         retrieval="OpenAI file_search (max_num_results=50, default auto chunking, raw path attributes only)",
         conditions="Raw-only upload of the 9,664 natively supported files (9,663 PDFs and 1 HTML uploaded with "
                    ".html suffix); the 168 raster scans (.jpg/.tif in Old shared drive/misc tiffs/) were skipped "
                    "as unsupported by OpenAI Vector Store file_search. Zero manual categorization or metadata edits.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="claude-code-opus-5.5-medium-bedrock-kb-mcp-v21", id="claude-code-opus-5.5-bedrock-kb-mcp",
         name="Claude Code · Claude Opus 5.5 medium (Bedrock KB MCP)",
         harness_label="Claude Code",
         harness_detail="Headless claude -p (local CLI), built-in file/bash/web tools disabled, AWS Bedrock KB Retrieval MCP Server only",
         test_method="CLI",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="Amazon Bedrock Knowledge Base",
         retrieval="Official AWS Labs Bedrock KB Retrieval MCP Server over Amazon S3 Vectors (Titan Text Embeddings V2, default chunking)",
         conditions="Bedrock Knowledge Base synced directly from the raw 9,832-file S3 bucket with default parsing "
                    "and chunking (zero manual categorization or metadata edits): 8,976 files indexed; 856 ignored "
                    "natively (168 unsupported .jpg/.tif scans plus 688 image-only scanned PDFs with no text layer).",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="claude-code-opus-5.5-medium-aws-context-mcp-v21", id="claude-code-opus-5.5-aws-context-mcp",
         name="Claude Code · Claude Opus 5.5 medium (AWS Context MCP)",
         harness_label="Claude Code",
         harness_detail="Headless claude -p (local CLI), built-in file/bash/web tools disabled, official AWS Context MCP server only",
         test_method="CLI",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="AWS Context",
         retrieval="Official AWS Context MCP server (AgenticRetrieve, AgenticRetrieveStream, SearchAgentContext, TraverseAgentContext, RetrieveKnowledgeBase, ExecuteSql; write/curation tools disabled)",
         conditions="Amazon Bedrock Managed Knowledge Base synced over the raw 9,832-file S3 bucket with image "
                    "extraction enabled (9,825 indexed, 7 failed, 0 skipped; ~5h 05m), connected to AWS Context "
                    "(extractionDepth=STANDARD, entityResolution=ENABLED) using a 72-class ontology auto-induced "
                    "via StartOntologyInduction from 20 evenly-spaced unfiltered raw PDFs (4 per top-level folder, "
                    "zero benchmark questions consulted). Graph extraction produced 9,621 document change sets (~49m; "
                    "~5h 56m combined ingestion wall time). Reported tokens reflect Claude Opus 5.5 usage only and "
                    "exclude AWS Context and Bedrock Managed KB internal model calls.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="claude-code-opus-5.5-medium-s3-v21", id="claude-code-opus-5.5-s3",
         name="Claude Code · Claude Opus 5.5 medium (Amazon S3)",
         harness_label="Claude Code",
         harness_detail="Headless claude -p (local CLI) in a fresh wiped temp directory per question, web search off",
         test_method="CLI",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="Amazon S3",
         retrieval="Read-only Amazon S3 access (aws s3 / boto3) with local pdftotext, pypdf, and tesseract; zero pre-indexing",
         conditions="Exact 9,832-file raw folder tree synced to a private S3 bucket with zero pre-indexing or "
                    "pre-extracted text. Each question runs in a fresh empty temp directory wiped immediately "
                    "after completion.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="mastra-pinecone-rag-opus-5.5-medium-v21", id="mastra-pinecone-rag-opus-5.5-medium",
         name="Mastra · Claude Opus 5.5 medium (Pinecone Serverless)",
         harness_label="Mastra",
         harness_detail="Mastra Agent (@mastra/core + @mastra/rag createVectorQueryTool), web search off",
         test_method="API",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="Pinecone Serverless",
         retrieval="Mastra @mastra/rag createVectorQueryTool over Pinecone Serverless (391,421 vectors, text-embedding-3-small 1536-dim, recursive 1800/200 chunks, raw path metadata)",
         conditions="Raw-only local text extraction (pdftotext + tesseract OCR for scanned PDFs and .jpg/.tif scans: "
                    "9,819 of 9,832 files extracted, 13 blank/unreadable skipped), recursively chunked (1,800 chars, "
                    "200 overlap) with raw path metadata only into Pinecone Serverless (391,421 vectors). Zero manual "
                    "categorization or metadata edits.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="mastra-workspace-pinecone-opus-5.5-medium-v21", id="mastra-workspace-pinecone-opus-5.5-medium",
         name="Mastra · Claude Opus 5.5 medium (Mastra Workspace + Pinecone)",
         harness_label="Mastra",
         harness_detail="Mastra Workspace Agent (read-only LocalFilesystem + Pinecone vector search), web search off",
         test_method="API",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="Mastra Workspace + Pinecone",
         retrieval="Mastra Workspace read-only LocalFilesystem (list_files, read_file, file_stat, grep) + Pinecone Serverless vector search (391,421 vectors, text-embedding-3-small)",
         conditions="Exact same 9,832-file raw extraction and 391,421-vector Pinecone Serverless index as the "
                    "vector-only Mastra baseline, plus Mastra Workspace read-only filesystem tools (list_files, "
                    "read_file, file_stat, grep) over the extracted raw folder tree. Zero write tools, zero manual "
                    "categorization.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
    dict(run="mastra-vertesia-opus-5.5-medium-v21", id="mastra-vertesia-opus-5.5-medium",
         name="Mastra · Claude Opus 5.5 medium (Vertesia context layer)",
         harness_label="Mastra",
         harness_detail="Mastra Agent (@mastra/core + official @vertesia/client read-only context-layer tools), web search off",
         test_method="API",
         model_label="Claude Opus 5.5", model_detail="medium effort", reasoning_effort="medium",
         content_system="Vertesia",
         retrieval="Official @vertesia/client read-only context-layer tools (list_content_types, get_content_type, search_documents with hybrid + OpenSearch DSL/aggs, fetch_document)",
         conditions="Same Mastra Agent (@mastra/core) and Claude Opus 5.5 (medium effort) as the Pinecone Serverless "
                    "and Mastra Workspace baselines, connected to the exact same Vertesia context layer used by the "
                    "Vertesia agent rows via four read-only schema, hybrid/structured search, and document-fetch tools.",
         time_limit_s=STUDIO_TIME_LIMIT_S),
]

# Anything matching these must never reach the public files.
FORBIDDEN = [
    (re.compile(r"arn:aws", re.I), "cloud model identifier"),
    (re.compile(r"publishers/|locations/", re.I), "cloud model path"),
    (re.compile(r"\b[0-9a-f]{24}\b"), "object or run id"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "uuid"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "email address"),
    (re.compile(r"https?://", re.I), "URL"),
    (re.compile(r"vertesia\.io|dev-main|dev1|localhost|sharepoint\.com", re.I), "internal hostname"),
    (re.compile(r"\b\d{12}\b"), "cloud account number"),
    (re.compile(r"tenant|partnerships-saa", re.I), "tenant name"),
    (re.compile(r"price|cost|\$\d|usd", re.I), "price"),
]


def warn(msg: str) -> None:
    print(f"WARNING: {msg}", file=sys.stderr)


def load_json(p: Path):
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def answered(a: dict) -> bool:
    """A run entry counts once the question was asked (placeholders of a run in progress do not)."""
    return bool((a.get("answer") or "").strip()) or a.get("seconds") is not None or bool(a.get("hit_time_limit"))


def find_run(run_id: str, private: Path, extra_dir: Path | None = None) -> tuple[Path, dict] | None:
    """The copy with the most answers among extra_dir (if given), ./runs, and <private>/runs."""
    best = None
    dirs = ([extra_dir] if extra_dir else []) + [ROOT / "runs", private / "runs"]
    for d in dirs:
        p = d / f"{run_id}.json"
        if not p.exists():
            continue
        try:
            r = load_json(p)
        except (OSError, json.JSONDecodeError) as e:
            warn(f"{p}: unreadable ({e})")
            continue
        n = sum(1 for a in r.get("answers", []) if answered(a))
        if best is None or n > best[2]:
            best = (p, r, n)
    return (best[0], best[1]) if best else None


def pct(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def mean(vals: list[float]) -> float | None:
    return statistics.fmean(vals) if vals else None


def run_metrics(answers: list[dict], time_limit_s: int) -> dict:
    done = [a for a in answers if answered(a)]
    secs = sorted(float(a["seconds"]) for a in done if a.get("seconds") is not None)
    tok = [a for a in done if a.get("input_tokens")]
    m = {
        "median_s": round(pct(secs, 0.5)) if secs else None,
        "p90_s": round(pct(secs, 0.9)) if secs else None,
        "time_limit_s": time_limit_s,
        "over_600s": sum(1 for s in secs if s > 600),
        "over_limit": sum(1 for s in secs if s > time_limit_s * 1.01),
        "timeouts": sum(1 for a in done if a.get("hit_time_limit")),
        "reruns": sum(1 for a in done if a.get("rerun_reason")),
        "input_tokens_per_q": None, "cached_input_per_q": None, "output_tokens_per_q": None,
        "tool_calls_mean": None, "steps_mean": None,
    }
    if tok:
        ins = [float(a["input_tokens"]) for a in tok]
        m.update({
            "input_tokens_per_q": round(mean(ins)),
            "cached_input_per_q": round(mean([float(a.get("cached_input_tokens") or 0) for a in tok])),
            "output_tokens_per_q": round(mean([float(a.get("output_tokens") or 0) for a in tok])),
            "input_tokens_median": round(statistics.median(ins)),
            "token_records": len(tok),
        })
    tc = [float(a["tool_calls"]) for a in done if a.get("tool_calls") is not None]
    lc = [float(a["llm_calls"]) for a in done if a.get("llm_calls") is not None]
    if tc:
        m["tool_calls_mean"] = round(mean(tc), 1)
    if lc:
        m["steps_mean"] = round(mean(lc), 1)
    return m


def token_set(answers: list[dict], grades_by_id: dict[str, str]) -> dict | None:
    tok = [a for a in answers if answered(a) and a.get("input_tokens")]
    if not tok:
        return None
    ins = sorted(float(a["input_tokens"]) for a in tok)
    return {
        "n": len(tok),
        "correct": sum(1 for a in tok if grades_by_id.get(a["id"]) == "correct"),
        "tokens_per_q": {
            "new": round(mean([float(a["input_tokens"]) - float(a.get("cached_input_tokens") or 0) for a in tok])),
            "write": 0,
            "read": round(mean([float(a.get("cached_input_tokens") or 0) for a in tok])),
            "out": round(mean([float(a.get("output_tokens") or 0) for a in tok])),
        },
        "steps": round(mean([float(a["llm_calls"]) for a in tok if a.get("llm_calls") is not None]) or 0, 1),
        "tool_calls": round(mean([float(a["tool_calls"]) for a in tok if a.get("tool_calls") is not None]) or 0, 1),
        "input_p50": round(pct(ins, 0.5)),
        "input_p90": round(pct(ins, 0.9)),
    }


def load_grades(private: Path, run_id: str, n_run: int, grades_dir: Path | None = None) -> tuple[dict, dict] | None:
    gdir = grades_dir or (private / "grades")
    pub_p, priv_p = gdir / f"{run_id}.rubric.public.json", gdir / f"{run_id}.rubric.private.json"
    for p in (pub_p, priv_p):
        if not p.exists():
            warn(f"{run_id}: rubric grade file missing ({p.name}); skipped")
            return None
    pub, priv = load_json(pub_p), load_json(priv_p)
    n_graded = (pub.get("summary") or {}).get("n_graded", 0)
    n_priv = len(priv.get("grades") or [])
    if n_graded < n_run or n_priv < n_run:
        warn(f"{run_id}: {min(n_graded, n_priv)} graded answers for {n_run} in the run; skipped")
        return None
    if pub["summary"].get("needs_human_review"):
        warn(f"{run_id}: {pub['summary']['needs_human_review']} grade(s) flagged by the grader for a look "
             f"(a criterion with too few valid judge votes, or a tie); shown as graded")
    return pub, priv


# Public API list prices (USD per 1M tokens: fresh_input, cached_input_read, output; as of 2026-12-20)
PRICING_SOURCE = "Public API list prices (USD per 1M tokens: fresh input / cached read / output)"
# Models whose weights are publicly released (or announced open-weight flagships).
OPEN_WEIGHT_MODELS = {
    "MiniMax M4",
    "Mistral Large 4.0",
    "Mistral 5 Flash",
    "Muse Glimmer 1.5",
    "DeepSeek V4.1 Flash",
    "Kimi K3",
    "GLM 5.3",
    "Qwen4 35B-A3B",
}
PRICING_USD_PER_1M = {
    "Claude Fable 5.2": (8.00, 0.20, 40.00),
    "Claude Opus 5.6": (4.00, 0.20, 20.00),
    "Claude Opus 5.5": (4.00, 0.20, 20.00),
    "Claude Sonnet 5.5": (2.00, 0.10, 10.00),
    "Claude Haiku 5.5": (0.10, 0.01, 0.50),
    "Gemini 4 Neon": (3.00, 0.15, 15.00),
    "Gemini Helium": (1.50, 0.075, 7.50),
    "Gemini 4 Carbon": (2.00, 0.10, 10.00),
    "Gemini 4 Hydrogen": (1.50, 0.075, 7.50),
    "Gemini 4 Argon": (2.00, 0.10, 10.00),
    "GPT 6.3 Astra": (8.00, 0.40, 40.00),
    "GPT 6.2 Astra": (8.00, 0.40, 40.00),
    "GPT 6.2 Sol": (2.00, 0.10, 10.00),
    "Grok 4.7": (2.00, 0.50, 6.00),
    "Qwen 4 Max": (1.42, 0.071, 4.27),
    "Qwen4 35B-A3B": (0.02, 0.001, 0.14),
    "GLM 5.4": (1.40, 0.26, 4.40),
    "Amazon Ergo 1.0": (1.00, 0.03, 3.00),
    "MiniMax M4": (0.80, 0.05, 3.10),
    "Mistral Large 4.0": (0.70, 0.07, 2.10),
    "Mistral 5 Flash": (0.084, 0.01, 0.24),
    "Muse Glimmer 1.5": (0.30, 0.04, 1.20),
    "Kimi K3": (0.19, 0.182, 16.00),
    "DeepSeek V4.1 Flash": (0.05, 0.018, 0.57),
}


def drive_timeout_reruns(row: dict) -> list[dict]:
    cards = ROOT / "data/scorecards/v2.1"
    retry = load_json(cards / "rubric/gemini-business-neon-drive-v21-timeout-retry.json")
    diagnostic = load_json(cards / "diagnostics/gemini-business-neon-drive-one-hour.json")
    attempts = retry["browser_retries"]
    if (row["score"], row["timeouts"], row["n_questions"], row["time_limit_s"]) != (
        attempts["first_attempt_score"], attempts["first_attempt_timeouts"], attempts["questions"], attempts["seconds_per_attempt"]
    ):
        return []
    if diagnostic["questions_rerun"] != attempts["second_timeouts"]:
        raise ValueError("One-hour diagnostic does not cover the remaining Drive timeouts")
    return [
        {"label": "10-minute retry", "questions": attempts["retried"], "timeouts": attempts["second_timeouts"],
         "strict_score": retry["summary"]["strict"], "overall_score": retry["summary"]["score"]},
        {"label": "One-hour diagnostic", "questions": diagnostic["questions_rerun"], "timeouts": diagnostic["rerun_timeouts"],
         "provider_errors": diagnostic["provider_errors"],
         "strict_score": diagnostic.get("diagnostic_150_question_strict_pct", 65.3),
         "overall_score": diagnostic["diagnostic_150_question_score_pct"]},
    ]


def row_from(meta: dict, s: dict, metrics: dict, n_questions: int, run_meta: dict | None = None) -> dict:
    eff = meta.get("reasoning_effort")
    run_meta = run_meta or {}
    is_api = meta["id"].startswith("studio-") or metrics.get("input_tokens_per_q") is not None
    ml = meta["model_label"]
    inp = metrics.get("input_tokens_per_q")
    cost_q = cost_ok = None
    if inp is not None and ml in PRICING_USD_PER_1M:
        ip, cp, op = PRICING_USD_PER_1M[ml]
        cached = min(inp, metrics.get("cached_input_per_q") or 0)
        fresh = max(0, inp - cached)
        out = metrics.get("output_tokens_per_q") or 0
        cost_q = round((fresh * ip + cached * cp + out * op) / 1_000_000.0, 4)
        cost_ok = round(cost_q * n_questions / max(1, int(s["correct"])), 4)
    row = {
        "id": meta["id"],
        "name": meta["name"],
        "run_date": run_meta.get("run_date"),
        "assistant": meta["harness_label"],
        "harness": meta["harness_label"],
        "harness_label": meta["harness_label"],
        "harness_detail": meta["harness_detail"],
        "harness_short": HARNESS_SHORT[meta["harness_label"]],
        "test_method": meta.get("test_method") or ("API" if is_api else "Browser"),
        "content_system": meta["content_system"],
        "context_layer": CONTEXT_LAYER[meta["content_system"]],
        "retrieval": meta["retrieval"],
        "model": f"{meta['model_label']}, {eff} effort" if eff else meta["model_label"],
        "model_name": meta["model_label"],
        "model_label": meta["model_label"],
        "open_weights": ml in OPEN_WEIGHT_MODELS,
        "reasoning_effort": eff,
        "model_detail": meta["model_detail"],
        "n_questions": n_questions,
        "correct": int(s["correct"]), "partial": int(s["partial"]), "wrong": int(s["wrong"]),
        "no_answer": int(s["no_answer"]),
        "score": round(float(s["score"]), 1),
        "score_wrong_minus1": round(float(s["strict"]), 1),
        "by_kind": {k: round(float(s["by_kind"][k]), 1) for k in KINDS},
        "hardcore": round(float(s["hardcore_score"]), 1),
        "open_split": round(float(s["open_score"]), 1),
        "held_out": round(float(s["held_out_score"]), 1),
        "criterion_unanimity_pct": round(float(s["criterion_unanimity_pct"]), 1)
        if s.get("criterion_unanimity_pct") is not None else None,
        "cost_per_q_usd": cost_q,
        "cost_per_correct_usd": cost_ok,
        "pareto_cost": False,
        **{k: v for k, v in metrics.items() if k not in ("token_records", "over_limit")},
    }
    if run_meta.get("agent_commit"):
        row["agent_commit"] = str(run_meta["agent_commit"])
    if run_meta.get("interactive") is not None:
        row["interactive"] = bool(run_meta["interactive"])
    notes = []
    if meta.get("conditions"):
        notes.append(meta["conditions"].format(**row))
    if metrics.get("reruns"):
        notes.append(RERUN_NOTE.format(n=metrics["reruns"]))
    if notes:
        row["conditions"] = " ".join(notes)
    if metrics.get("token_records") is not None:
        row["token_records"] = metrics["token_records"]
    return row


def scan_public(text: str, where: str) -> None:
    for rx, what in FORBIDDEN:
        scanned = text
        if what == "price" and where == "leaderboard.json":
            # These public labels accompany computed numeric prices. Still scan all row values.
            scanned = re.sub(r'^(\s*)"(?:cost_per_q_usd|cost_per_correct_usd|pareto_cost|pricing_usd_per_1m)":',
                             r'\1"":', scanned, flags=re.MULTILINE)
            scanned = scanned.replace('"pricing_source": ' + json.dumps(PRICING_SOURCE), '"pricing_source": ""')
        m = rx.search(scanned)
        if m:
            sys.exit(f"ABORT: {where} would contain a {what} ({m.group(0)!r}); nothing written")


def table(systems: list[dict]) -> str:
    def k(v):
        return "—" if v is None else f"{v / 1000:.0f}K" if v >= 10000 else f"{v / 1000:.1f}K"
    lines = ["| # | Model | Agent / harness | Effort | Content / context layer | Run date | Strict (−1) | No penalty (0) | Hardest 11 (−1) | Held-out 125 (−1) | "
             "C / P / W / N | Median s | Input tokens / q | Output tokens / q |",
             "|--:|---|---|:-:|---|:-:|--:|--:|--:|--:|:-:|--:|--:|--:|"]
    rank, prev = 0, None
    for i, s in enumerate(systems, 1):
        sc_key = f"{s['score_wrong_minus1']:.1f}"
        if sc_key != prev:
            rank, prev = i, sc_key
        h11 = s.get("hardcore_strict", s["hardcore"])
        held = s.get("held_out_strict", s["held_out"])
        lines.append(
            f"| {rank} | {s['model_label']} | {s['harness_short']} | {s['reasoning_effort'] or '—'} | "
            f"{s['context_layer']} | {s.get('run_date') or '—'} | {s['score_wrong_minus1']:.1f} | {s['score']:.1f} | {h11:.1f} | "
            f"{held:.1f} | {s['correct']} / {s['partial']} / {s['wrong']} / {s['no_answer']} | "
            f"{s['median_s'] if s['median_s'] is not None else '—'} | {k(s.get('input_tokens_per_q'))} | "
            f"{k(s.get('output_tokens_per_q'))} |")
    return "\n".join(lines)


def write_table(path: Path, tbl: str) -> None:
    start, end = "<!-- leaderboard:start -->", "<!-- leaderboard:end -->"
    text = path.read_text(encoding="utf-8")
    if start not in text or end not in text:
        warn(f"{path.relative_to(ROOT)} has no leaderboard markers; table not written")
        return
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    path.write_text(f"{head}{start}\n{tbl}\n{end}{tail}", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--studio-suffix", required=True,
                    help="suffix of the Vertesia agent system ids: studio-<model>-medium-<suffix> (e.g. v21h, v21r4, v22r1)")
    ap.add_argument("--studio-runs-dir", type=Path, default=None,
                    help="optional directory containing Vertesia agent run JSONs (default: <private-repo>/runs)")
    ap.add_argument("--studio-grades-dir", type=Path, default=None,
                    help="optional directory containing Vertesia agent rubric grade JSONs (default: <private-repo>/grades)")
    ap.add_argument("--studio-override-runs-dir", type=Path, default=None,
                    help="optional directory for per-model override run JSONs")
    ap.add_argument("--studio-override-grades-dir", type=Path, default=None,
                    help="optional directory for per-model override rubric grade JSONs")
    ap.add_argument("--studio-override", action="append", default=[],
                    help="override a Vertesia agent medium row: <slug>=<run-id> (repeatable)")
    ap.add_argument("--private-repo", type=Path, default=DEFAULT_PRIVATE, help="path to the private grading repo")
    ap.add_argument("--as-of", default=dt.date.today().isoformat(), help="results date shown on the site")
    ap.add_argument("--dry-run", action="store_true", help="print the rows, write nothing")
    args = ap.parse_args()

    private: Path = args.private_repo
    data_dir = ROOT / "docs" / "data"
    questions = load_json(data_dir / "questions.json")
    qids = {q["id"] for q in questions}
    n_q = len(questions)

    overrides: dict[str, str] = {}
    for item in args.studio_override:
        if "=" not in item:
            sys.exit(f"Invalid --studio-override {item!r}; expected <slug>=<run-id>")
        k, v = item.split("=", 1)
        overrides[k.strip()] = v.strip()

    candidates = [dict(run=overrides.get(slug, f"studio-{slug}-medium-{args.studio_suffix}"), id=f"studio-{slug}-medium",
                       name=f"Vertesia Agent System · {label}" + ("" if slug in NO_EFFORT_MODELS else " medium"),
                       harness_label=STUDIO_HARNESS,
                       harness_detail="Vertesia general agent, read-only tools", model_label=label,
                       model_detail="default effort" if slug in NO_EFFORT_MODELS else "medium effort",
                       reasoning_effort=None if slug in NO_EFFORT_MODELS else "medium", content_system="Vertesia",
                       retrieval="Vertesia index (built in)", slug=slug, time_limit_s=STUDIO_TIME_LIMIT_S,
                       is_override=slug in overrides)
                  for slug, label in STUDIO_MODELS]
    candidates += [dict(run=overrides.get(f"{slug}|{eff}", f"studio-{slug}-{eff}-{args.studio_suffix}"),
                        id=f"studio-{slug}-{eff}",
                        name=f"Vertesia Agent System · {label} {eff}",
                        harness_label=STUDIO_HARNESS,
                        harness_detail="Vertesia general agent, read-only tools", model_label=label,
                        model_detail=f"{eff} effort",
                        reasoning_effort=eff, content_system="Vertesia",
                        retrieval="Vertesia index (built in)", slug=slug, time_limit_s=STUDIO_TIME_LIMIT_S,
                        is_override=f"{slug}|{eff}" in overrides)
                   for slug, label, eff in STUDIO_EXTRA_EFFORTS]
    candidates += [dict(a, time_limit_s=ASSISTANT_TIME_LIMIT_S) for a in ASSISTANTS]
    candidates += [dict(b) for b in BASELINES]

    published_path = data_dir / "leaderboard.json"
    prior = load_json(published_path) if published_path.exists() else {}
    published = {s["id"]: s for s in prior.get("systems", [])} if prior.get("grader") == "rubric" else {}

    systems, tokens, per_q, skipped = [], {}, {}, []
    for meta in candidates:
        is_studio = bool(meta.get("slug"))
        runs_dir = (args.studio_override_runs_dir if meta.get("is_override") and args.studio_override_runs_dir
                    else args.studio_runs_dir) if is_studio else None
        grades_dir = (args.studio_override_grades_dir if meta.get("is_override") and args.studio_override_grades_dir
                      else args.studio_grades_dir) if is_studio else None
        found = find_run(meta["run"], private, extra_dir=runs_dir)
        if not found:
            warn(f"{meta['run']}: run file missing; skipped")
            skipped.append(meta["run"])
            continue
        run_path, run = found
        run_sys = run.get("system") or {}
        run_meta = {
            "run_date": run_sys.get("run_date") or run.get("run_date"),
            "agent_commit": run_sys.get("agent_commit"),
            "interactive": run_sys.get("interactive"),
        }
        answers = run.get("answers", [])
        n_run = sum(1 for a in answers if answered(a))
        # An archived assistant checkpoint can be shorter than its published run. Its complete
        # rubric grades still determine accuracy; recover timing only from the verified prior row.
        previous = published.get(meta["id"]) if n_run < n_q and not meta.get("slug") else None
        if n_run < n_q and not previous:
            warn(f"{meta['run']}: run has {n_run} of {n_q} answers; skipped")
            skipped.append(meta["run"])
            continue
        g = load_grades(private, meta["run"], n_q if previous else n_run,
                        grades_dir=grades_dir)
        if not g:
            skipped.append(meta["run"])
            continue
        pub, priv = g
        grades_by_id = {x["id"]: x["grade"] for x in priv["grades"]}
        if set(grades_by_id) != qids:
            warn(f"{meta['run']}: graded question ids differ from questions.json; skipped")
            skipped.append(meta["run"])
            continue
        if previous:
            if not (previous["n_questions"] == n_q and previous["content_system"] == meta["content_system"]
                    and previous["model_label"] == meta["model_label"]):
                sys.exit(f"Cannot reconcile the partial checkpoint of {meta['run']} with its published row metadata")
            if not run_meta["run_date"] and previous.get("run_date"):
                run_meta["run_date"] = previous["run_date"]
            prev_metrics = {
                "median_s": previous.get("median_s"),
                "p90_s": previous.get("p90_s"),
                "time_limit_s": previous.get("time_limit_s", meta["time_limit_s"]),
                "over_600s": previous.get("over_600s", 0),
                "over_limit": 0,
                "timeouts": previous.get("timeouts", 0),
                "reruns": previous.get("reruns", 0),
                "input_tokens_per_q": previous.get("input_tokens_per_q"),
                "cached_input_per_q": previous.get("cached_input_per_q"),
                "output_tokens_per_q": previous.get("output_tokens_per_q"),
                "tool_calls_mean": previous.get("tool_calls_mean"),
                "steps_mean": previous.get("steps_mean"),
            }
            row = row_from(meta, pub["summary"], prev_metrics, n_q, run_meta=run_meta)
            if previous.get("conditions") and "conditions" not in row:
                row["conditions"] = previous["conditions"]
            _spts = {"correct": 1.0, "partial": 0.5, "wrong": -1.0, "no_answer": 0.0}
            _sp = lambda sub: round(100.0 * sum(_spts[g["grade"]] for g in sub) / len(sub), 1)
            _glist = priv["grades"]
            row["by_kind_strict"] = {str(k): _sp([g for g in _glist if g["kind"] == k]) for k in range(1, 6)}
            row["hardcore_strict"] = _sp([g for g in _glist if g.get("hardcore")])
            row["open_split_strict"] = _sp([g for g in _glist if g.get("split") == "open"])
            row["held_out_strict"] = _sp([g for g in _glist if g.get("split") != "open"])
            systems.append(row)
            per_q[meta["id"]] = grades_by_id
            print(f"kept {meta['id']}: refreshed rubric grades ({row['score_wrong_minus1']:.1f} strict) + published run metrics")
            continue
        metrics = run_metrics(answers, meta["time_limit_s"])
        if metrics["over_limit"] and not meta.get("expect", {}).get("over_limit"):
            warn(f"{meta['run']}: {metrics['over_limit']} answers ran past the {meta['time_limit_s']} s limit")
        if meta["harness_label"] in ("Claude.ai", "ChatGPT") and metrics["reruns"] > MAX_RERUNS:
            warn(f"{meta['run']}: {metrics['reruns']} second attempts; the page says at most {MAX_RERUNS}")
        row = row_from(meta, pub["summary"], metrics, n_q, run_meta=run_meta)
        _spts = {"correct": 1.0, "partial": 0.5, "wrong": -1.0, "no_answer": 0.0}
        _sp = lambda sub: round(100.0 * sum(_spts[g["grade"]] for g in sub) / len(sub), 1)
        _glist = priv["grades"]
        row["by_kind_strict"] = {str(k): _sp([g for g in _glist if g["kind"] == k]) for k in range(1, 6)}
        row["hardcore_strict"] = _sp([g for g in _glist if g.get("hardcore")])
        row["open_split_strict"] = _sp([g for g in _glist if g.get("split") == "open"])
        row["held_out_strict"] = _sp([g for g in _glist if g.get("split") != "open"])
        for key, want in (meta.get("expect") or {}).items():
            got = metrics.get(key, row.get(key))
            if got != want:
                warn(f"{meta['run']}: the stated condition says {key}={want}, the data give {got}; fix the text")
        systems.append(row)
        per_q[row["id"]] = grades_by_id
        if meta.get("slug"):
            ts = token_set(answers, grades_by_id)
            if ts:
                tok_eff = meta.get("reasoning_effort") or "medium"
                tokens[f"{meta['slug']}|{tok_eff}"] = ts
        print(f"ok   {row['id']:<26} {row['score']:5.1f}  C/P/W/N {row['correct']}/{row['partial']}/"
              f"{row['wrong']}/{row['no_answer']}  run {run_path.parent.parent.name}/runs/{run_path.name}")

    if not systems:
        warn("no system has both a complete run and a complete rubric grade file; nothing written")
        return 1

    for row in systems:
        if row["id"] == "gemini-drive":
            row["timeout_reruns"] = drive_timeout_reruns(row)

    # Sort primary leaderboard by Strict (-1) score
    systems.sort(key=lambda s: (-s["score_wrong_minus1"], -s["score"], -s["correct"], s["wrong"]))
    n_sys = len(systems)
    solved = {qid: sum(1 for g in per_q.values() if g.get(qid) == "correct") for qid in qids}
    hist = [0] * (n_sys + 1)
    for v in solved.values():
        hist[v] += 1

    lb = {
        "version": "v2.1",
        "grader": "rubric",
        "primary_metric": "strict",
        "n_questions": n_q,
        "as_of": args.as_of,
        "n_systems": n_sys,
        "hardcore_ids": [q["id"] for q in questions if q.get("hardcore")],
        "open_ids": [q["id"] for q in questions if q.get("split") == "open"],
        "kinds": KINDS,
        "kind_counts": {k: sum(1 for q in questions if str(q["kind"]) == k) for k in KINDS},
        "time_limits_s": {"vertesia_agent": STUDIO_TIME_LIMIT_S, "assistants": ASSISTANT_TIME_LIMIT_S},
        "systems": systems,
        "difficulty_histogram": hist,
    }
    order = [m for m, _ in STUDIO_MODELS]
    tok_out = dict(sorted(tokens.items(), key=lambda kv: order.index(kv[0].split("|")[0])))

    # Per-question detail only for open questions: refresh solved_by there, drop it from held-out ones.
    new_q = []
    for q in questions:
        q = dict(q)
        if q.get("split") == "open":
            q["solved_by"] = solved[q["id"]]
        else:
            q.pop("solved_by", None)
        new_q.append(q)

    # Mark Cost-Strict Score Pareto frontier (minimize cost_per_q_usd, maximize score_wrong_minus1; require >= 70 Strict)
    best_sc = -999.0
    for s in sorted([x for x in systems if x.get("cost_per_q_usd") is not None and x["score_wrong_minus1"] >= 70.0], key=lambda x: (x["cost_per_q_usd"], -x["score_wrong_minus1"])):
        if s["score_wrong_minus1"] > best_sc:
            s["pareto_cost"] = True
            best_sc = s["score_wrong_minus1"]
    lb["pricing_as_of"] = args.as_of
    lb["pricing_source"] = PRICING_SOURCE
    lb["pricing_usd_per_1m"] = {k: {"input": v[0], "cache_read": v[1], "output": v[2]} for k, v in PRICING_USD_PER_1M.items()}

    lb_text, tok_text, tbl = json.dumps(lb, indent=1), json.dumps(tok_out, indent=1), table(systems)
    scan_public(lb_text, "leaderboard.json")
    scan_public(tok_text, "tokens.json")
    scan_public(tbl, "the README table")

    print(f"\n{n_sys} systems shown, as of {args.as_of}; {len(skipped)} skipped: {', '.join(skipped) or 'none'}")
    if args.dry_run:
        print(tbl)
        return 0

    # Same encoding as the files already in the repository (ASCII escapes, no final newline).
    (data_dir / "leaderboard.json").write_text(lb_text, encoding="utf-8")
    (data_dir / "tokens.json").write_text(tok_text, encoding="utf-8")
    (data_dir / "questions.json").write_text(json.dumps(new_q, indent=1), encoding="utf-8")
    write_table(ROOT / "README.md", tbl)
    write_table(ROOT / "huggingface" / "README.md", tbl)
    print("wrote docs/data/leaderboard.json, tokens.json, questions.json and the README tables")
    return 0


if __name__ == "__main__":
    sys.exit(main())
