# Paper Trail: Benchmarking Models, Harnesses, and Content Systems on Enterprise Documents

**[Website](https://baliseresearch.com/paper-trail/) · [Dataset on Hugging Face](https://huggingface.co/datasets/baliseai/paper-trail) · [Leaderboard](#leaderboard) · [Submit a system](#submitting-results)**

Paper Trail asks **150 work questions over 9,832 real NASA records** downloaded directly from `nasa.gov`: partnership agreements, procurement
contracts, audits, directives, technical reports and old backups, filed the way working archives end up. Tasks range from finding a clause to listing all
agreements that meet a condition. The files are public NASA records, so anyone can rebuild the library, and the
reference answers come from the documents themselves.

Each result reports the **agent or harness** that ran, the **model** it used, and the **content or context layer** it read the documents from, spanning content repositories (SharePoint, Google Drive), raw object storage (Amazon S3), vector RAG (Bedrock Knowledge Base, OpenAI Vector Store, Pinecone Serverless), managed context graphs (AWS Context), agent workspaces (Mastra Workspace + Pinecone), and structured context layers (Vertesia, SharePoint + Vertesia).

**Governance and disclosure.** Paper Trail is run by Eric Barroca at Balise Research; Eric is also founder and CEO of Vertesia, whose context layer appears in the Vertesia agent rows, the Mastra + Vertesia row, and assistant rows labeled "SharePoint search + Vertesia context layer." The 125 held-out answer keys, scoring rubrics, and unpublished results stay with Eric at Balise Research and are not shared with Vertesia. Every stack is evaluated over the same 9,832 real NASA records and graded by the same three-model jury (Claude Opus 5.5, GPT 6.2 Sol, Gemini 4 Neon) with system metadata stripped; all three jury models are also systems under test, including the current top row. External submissions are welcome from any team at [baliseresearch.com/paper-trail/submit/](https://baliseresearch.com/paper-trail/submit/).

For the submission format and run rules, see
[Submitting results](#submitting-results).

- **Version:** `v2.1.0` (**spec frozen** December 5, 2026: 150 questions over 9,832 public NASA documents; rubrics `2.1-r6`; SHA-256 manifest in `data/v2.1-checksums.sha256`). New submissions may continue to be scored against the immutable v2.1 specification and appended to the living v2.1 leaderboard.
- **Changes in v2.1:** P48–P58 replace M2, M33, M37, M44, M52, M53, Q8, Q10, N3, N7, and P1.
  These prompts had answers in previously published material. The [eight former open examples](docs/data/archived-open-examples.json) remain available for practice.
  Existing runs need fresh answers for P48–P58. The leaderboard below is on all 150 v2.1 questions.
- **Reference date:** treat today as **November 23, 2026** ("next quarter" is January–March 2027).
- **Held-out set:** 25 open questions (5 per kind) publish their answer and source files; the other 125 keep their
  answers private so scores stay comparable.
- **Raw manifest only:** `data/documents.parquet` ships only raw file metadata and `nasa.gov` URLs (no extracted text
  and no pre-assigned document types); every system under test must ingest and process the raw files itself.

## Leaderboard

Primary scores use **Strict (−1)** on all 150 questions of v2.1 (`correct = +1`, `partial = +0.5`, `no answer = 0`, `wrong = −1`; scale −100 to +100), graded with the rubric grader in [GRADING.md](GRADING.md). **No penalty (0)** scores (`wrong = 0`) are listed alongside for reference.
C / P / W / N = correct / partial / wrong / no answer. Tokens are means per question; we report tokens, not prices.

<!-- leaderboard:start -->
| # | Model | Agent / harness | Effort | Content / context layer | Run date | Strict (−1) | No penalty (0) | Hardest 11 (−1) | Held-out 125 (−1) | C / P / W / N | Median s | Input tokens / q | Output tokens / q |
|--:|---|---|:-:|---|:-:|--:|--:|--:|--:|:-:|--:|--:|--:|
| 1 | Gemini 4 Neon | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 99.3 | 99.3 | 100.0 | 99.2 | 149 / 0 / 0 / 1 | 146 | 642K | 14K |
| 1 | Gemini Helium | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 99.3 | 99.3 | 95.5 | 99.2 | 148 / 2 / 0 / 0 | 73 | 506K | 9.0K |
| 3 | Claude Opus 5.5 | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 98.0 | 98.0 | 86.4 | 97.6 | 144 / 6 / 0 / 0 | 55 | 337K | 4.6K |
| 3 | Claude Fable 5.2 | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 98.0 | 98.0 | 95.5 | 97.6 | 144 / 6 / 0 / 0 | 73 | 387K | 7.8K |
| 5 | Gemini 4 Hydrogen | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 97.7 | 98.3 | 81.8 | 97.2 | 146 / 3 / 1 / 0 | 234 | 2654K | 27K |
| 6 | Claude Opus 5.6 | Vertesia agent | medium | Vertesia context layer | 2026-12-22 | 97.0 | 97.0 | 86.4 | 96.8 | 141 / 9 / 0 / 0 | 62 | 450K | 8.8K |
| 7 | Gemini 4 Carbon | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 96.3 | 97.7 | 95.5 | 97.2 | 145 / 3 / 2 / 0 | 672 | 2580K | 31K |
| 7 | MiniMax M4 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 96.3 | 96.3 | 81.8 | 95.6 | 139 / 11 / 0 / 0 | 145 | 1197K | 11K |
| 9 | GPT 6.2 Astra | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 95.7 | 97.0 | 86.4 | 94.8 | 143 / 5 / 2 / 0 | 80 | 321K | 2.2K |
| 9 | Claude Opus 5.5 | Claude.ai | medium | SharePoint search + Vertesia context layer | 2026-11-27 | 95.7 | 96.3 | 90.9 | 96.8 | 140 / 9 / 1 / 0 | 68 | — | — |
| 11 | GPT 6.3 Astra | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 95.0 | 96.3 | 95.5 | 94.0 | 141 / 7 / 2 / 0 | 62 | 262K | 2.4K |
| 12 | GLM 5.4 | Vertesia agent | high | Vertesia context layer | 2026-12-12 | 94.3 | 95.7 | 95.5 | 93.6 | 139 / 9 / 2 / 0 | 159 | 846K | 10K |
| 13 | GPT 6.2 Sol | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 94.0 | 94.7 | 86.4 | 92.8 | 135 / 14 / 1 / 0 | 75 | 395K | 3.4K |
| 14 | DeepSeek V4.1 Flash | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 93.7 | 94.3 | 68.2 | 92.4 | 134 / 15 / 1 / 0 | 133 | 1032K | 21K |
| 14 | Kimi K3 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 93.7 | 93.7 | 86.4 | 93.6 | 135 / 11 / 0 / 4 | 137 | 799K | 14K |
| 16 | Claude Opus 5.5 | Mastra | medium | Vertesia context layer | 2026-12-16 | 93.0 | 94.3 | 81.8 | 93.2 | 135 / 13 / 2 / 0 | 33 | 205K | 3.8K |
| 17 | Amazon Ergo 1.0 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 92.3 | 94.3 | 63.6 | 92.4 | 136 / 11 / 3 / 0 | 113 | 1137K | 23K |
| 18 | Grok 4.7 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 90.7 | 92.7 | 81.8 | 89.6 | 131 / 16 / 3 / 0 | 135 | 752K | 5.5K |
| 18 | Mistral 5 Flash | Vertesia agent | medium | Vertesia context layer | 2026-12-19 | 90.7 | 92.0 | 77.3 | 89.6 | 128 / 20 / 2 / 0 | 135 | 939K | 15K |
| 20 | GLM 5.3 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 90.3 | 93.0 | 77.3 | 91.6 | 134 / 11 / 4 / 1 | 159 | 861K | 24K |
| 21 | Mistral Large 4.0 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 89.3 | 92.0 | 68.2 | 88.0 | 130 / 16 / 4 / 0 | 151 | 701K | 11K |
| 21 | Muse Glimmer 1.5 | Vertesia agent | medium | Vertesia context layer | 2026-12-22 | 89.3 | 90.7 | 72.7 | 88.4 | 124 / 24 / 2 / 0 | 39 | 395K | 4.7K |
| 23 | Claude Sonnet 5.5 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 89.0 | 91.0 | 63.6 | 86.8 | 126 / 21 / 3 / 0 | 38 | 237K | 3.2K |
| 23 | GPT 6.2 | ChatGPT | medium | SharePoint search + Vertesia context layer | 2026-11-28 | 89.0 | 91.0 | 72.7 | 88.0 | 126 / 21 / 3 / 0 | 29 | — | — |
| 25 | Qwen 4 Max | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 88.3 | 91.7 | 45.5 | 86.8 | 130 / 15 / 5 / 0 | 113 | 474K | 11K |
| 26 | GLM 5.4 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 88.0 | 90.7 | 59.1 | 87.6 | 126 / 20 / 4 / 0 | 78 | 420K | 4.7K |
| 27 | GPT 5.6 Sol | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 87.3 | 90.7 | 68.2 | 85.2 | 127 / 18 / 5 / 0 | 74 | 384K | 4.0K |
| 28 | Muse Glimmer 1.5 | Vertesia agent | high | Vertesia context layer | 2026-12-22 | 87.0 | 90.3 | 63.6 | 86.4 | 126 / 19 / 5 / 0 | 70 | 542K | 6.9K |
| 29 | Qwen4 35B-A3B | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 86.3 | 89.0 | 77.3 | 86.0 | 121 / 25 / 4 / 0 | 56 | 576K | 13K |
| 30 | Muse Wonder 1.0 | Vertesia agent | — | Vertesia context layer | 2026-12-12 | 85.3 | 85.3 | 90.9 | 86.0 | 123 / 10 / 0 / 17 | 73 | 592K | 7.2K |
| 31 | Auto | Copilot Cowork | — | SharePoint search + Vertesia context layer | 2026-11-28 | 82.3 | 86.3 | 54.5 | 83.6 | 121 / 17 / 6 / 6 | 76 | — | — |
| 32 | Qwen4 35B-A3B | Vertesia agent | high | Vertesia context layer | 2026-12-12 | 81.0 | 87.0 | 13.6 | 78.0 | 120 / 21 / 9 / 0 | 64 | 505K | 8.9K |
| 33 | Muse Spark 1.3 | Vertesia agent | — | Vertesia context layer | 2026-12-12 | 79.3 | 82.0 | 40.9 | 79.2 | 116 / 14 / 4 / 16 | 52 | 478K | 12K |
| 34 | Claude Opus 5.5 | Claude Code | medium | Amazon S3 (raw files) | 2026-11-30 | 77.3 | 84.0 | 45.5 | 74.4 | 116 / 20 / 10 / 4 | 376 | 785K | 8.8K |
| 35 | Claude Haiku 5.5 | Vertesia agent | medium | Vertesia context layer | 2026-12-12 | 72.7 | 82.7 | 36.4 | 70.0 | 114 / 20 / 15 / 1 | 78 | 407K | 8.3K |
| 36 | Gemini 4 Neon | Gemini Business | — | Google Drive search | 2026-11-28 | 67.0 | 72.3 | 59.1 | 63.2 | 102 / 13 / 8 / 27 | 212 | — | — |
| 37 | Claude Opus 5.5 | Mastra | medium | Mastra Workspace + Pinecone | 2026-12-16 | 65.0 | 75.7 | 36.4 | 64.4 | 96 / 35 / 16 / 3 | 37 | 389K | 5.3K |
| 38 | Auto | Copilot Chat | — | SharePoint search + Vertesia context layer | 2026-11-28 | 61.3 | 75.3 | -4.5 | 62.4 | 99 / 28 / 21 / 2 | 50 | — | — |
| 39 | Claude Opus 5.5 | Mastra | medium | Pinecone Serverless | 2026-12-16 | 46.3 | 66.3 | 22.7 | 45.2 | 81 / 37 / 30 / 2 | 38 | 660K | 3.7K |
| 40 | Claude Opus 5.5 | Claude.ai | medium | SharePoint search | 2026-11-28 | 42.3 | 59.7 | 27.3 | 40.0 | 75 / 29 / 26 / 20 | 56 | — | — |
| 41 | Claude Opus 5.5 | Claude Code | medium | AWS Context | 2026-12-19 | 39.7 | 63.0 | -13.6 | 42.8 | 81 / 27 / 35 / 7 | 128 | 853K | 6.7K |
| 42 | GPT 6.2 | ChatGPT | medium | SharePoint search | 2026-11-28 | 34.3 | 58.3 | -4.5 | 34.8 | 72 / 31 / 36 / 11 | 35 | — | — |
| 43 | GPT 6.2 Sol | OpenAI Responses API | medium | OpenAI Vector Store | 2026-11-30 | 24.7 | 52.0 | -31.8 | 24.0 | 62 / 32 / 41 / 15 | 37 | 71K | 1.0K |
| 44 | Claude Opus 5.5 | Claude Code | medium | Bedrock Knowledge Base | 2026-11-30 | 22.3 | 52.3 | 0.0 | 20.0 | 60 / 37 / 45 / 8 | 45 | 672K | 4.6K |
| 45 | Auto | Copilot Chat | — | SharePoint search | 2026-11-28 | 22.0 | 51.3 | -18.2 | 24.4 | 64 / 26 / 44 / 16 | 32 | — | — |
| 46 | Auto | Copilot Cowork | — | SharePoint search | 2026-11-28 | -3.7 | 13.7 | 9.1 | -7.6 | 12 / 17 / 26 / 95 | 23 | — | — |
<!-- leaderboard:end -->

**How to read the rows.** Each row names three layers: the **agent / harness** that plans, calls tools and writes
the answer; the **model** it runs; and the **content / context layer** it reads the documents from (across 10 backends spanning content repositories, raw object storage, vector RAG, managed context graphs, agent workspaces, and structured context layers).

- **Vertesia agent** on the **Vertesia context layer** (*structured context layer*): Vertesia's general-purpose agent (Vertesia Agent System) with
  read-only tools. The documents are stored in Vertesia, which converts, OCRs, types and indexes them, and the agent
  searches them there. Only the model (or reasoning effort) changes between these rows (24 at medium effort including Gemini Helium, Mistral 5 Flash, Muse Glimmer 1.5, and GPT 6.3 Astra; 3 at high effort: GLM 5.4, Qwen4 35B-A3B, and Muse Glimmer 1.5; plus Muse Wonder 1.0 and Muse Spark 1.3 at default effort; pinned commits `8a241c498c` on 2026-12-19/22 and `d02c873037` on 2026-12-12, with each row's exact run date shown above).
- **Mastra** on three backends (same `@mastra/core` harness and `Claude Opus 5.5` medium, varying only the retrieval backend; reproducible scripts in `scripts/baselines/mastra-pinecone/`):
  - **Pinecone Serverless** (*vector RAG*): raw local text/OCR extraction (`pdftotext` + `tesseract`; 9,819 of 9,832 files extracted), recursively chunked (1,800 chars, 200 overlap) with raw path metadata only into Pinecone Serverless (`391,421` vectors, `text-embedding-3-small`), queried via `@mastra/rag` `createVectorQueryTool`.
  - **Mastra Workspace + Pinecone** (*agent workspace + vector store*): same raw extraction and 391,421-vector Pinecone index plus Mastra Workspace read-only `LocalFilesystem` tools (`list_files`, `read_file`, `file_stat`, `grep`) over the raw folder tree.
  - **Vertesia context layer** (*structured context layer*): same Mastra agent connected via official `@vertesia/client` read-only tools (`list_content_types`, `get_content_type`, `search_documents` with hybrid + OpenSearch DSL/aggs, `fetch_document`).
- An assistant (**Claude.ai**, **ChatGPT**, Microsoft 365 **Copilot Chat** or **Copilot Cowork**) on
  **SharePoint search + Vertesia context layer** (*repository + structured context layer*): the documents stay in a SharePoint library. The assistant keeps its own
  SharePoint search and also gets a search tool over Vertesia's context layer over the same library, through a connector, app or plugin.
- The same assistants on **SharePoint search** alone (*content repository*): only their own SharePoint search.
- **Gemini Business** on **Google Drive search** (*content repository*): Gemini 4 Neon and native Google Drive connector in a fresh chat per question. The shared drive held all 9,832 release files. Web search and the Vertesia connector were off.
- **Claude Code** on **Amazon S3 (raw files)** (*object store*): `Claude Opus 5.5` (medium effort) via headless `claude -p` in a fresh empty temp directory wiped after every question (web search off, 3,600 s cap), with read-only S3 access (`aws s3` / `boto3`) plus local `pdftotext`, `pypdf`, and `tesseract` over the exact 9,832-file raw folder tree with zero pre-indexing or pre-extracted text.
- **OpenAI Responses API** on **OpenAI Vector Store** (*vector RAG*): `GPT 6.2 Sol` (medium effort) using hosted `file_search` (`max_num_results=50`, default auto chunking, web search off). Raw upload of the 9,664 natively supported files (9,663 PDFs + 1 HTML); the 168 `.jpg`/`.tif` scans in `Old shared drive/misc tiffs/` were skipped as unsupported by OpenAI Vector Store.
- **Claude Code** on **Bedrock Knowledge Base** (*vector RAG*): `Claude Opus 5.5` (medium effort) via headless `claude -p` connected exclusively to AWS's official Bedrock KB Retrieval MCP Server (built-in file/bash/web tools disabled) over an Amazon Bedrock Knowledge Base (Amazon S3 Vectors + Titan Text Embeddings V2, default parsing/chunking) synced from the raw 9,832-file S3 bucket (`8,976` indexed; `856` ignored natively as unsupported raster scans or image-only PDFs).
- **Claude Code** on **AWS Context** (*managed context graph*): `Claude Opus 5.5` (medium effort) via headless `claude -p` connected exclusively to the official AWS Context MCP server (`AgenticRetrieve`, `AgenticRetrieveStream`, `SearchAgentContext`, `TraverseAgentContext`, `RetrieveKnowledgeBase`, `ExecuteSql`; built-in file/bash/web tools and write/curation MCP tools disabled) over an Amazon Bedrock Managed Knowledge Base (`imageExtractionStatus=ENABLED`; `9,825/9,832` indexed, `7` failed, ~5h 05m) connected to AWS Context (`extractionDepth=STANDARD`, `entityResolution=ENABLED`) with a 72-class ontology auto-induced via `StartOntologyInduction` from 20 evenly-spaced unfiltered raw PDFs (`9,621` document change sets extracted, ~49m; ~5h 56m combined ingestion wall time; reproducible runner in `scripts/baselines/run_claude_code_aws_context_mcp.py`).

**Run conditions.**

- **Time limits:** one-hour (3,600 s) per-question limit for API/CLI runs; 10-minute (600 s) cap for browser assistants (with a one-hour diagnostic check noted on Gemini Business).
- A browser assistant may retry a question once if its first attempt times out. All other questions get one attempt. Gemini Business reached the 600-second cap on 24 first attempts.
- Copilot's model is `Auto`: Copilot picks the model and does not say which one answered.
- Copilot Chat + Vertesia: the Vertesia search skill was attached by hand in every chat; without it Copilot did not
  call Vertesia. Copilot used Vertesia in 133 of the 150 answers. Copilot Cowork + Vertesia used Vertesia in 140 of
  the 150.
- Copilot Cowork alone gave no answer on 95 of the 150 questions because its file search found nothing, and 26 wrong answers pulled its Strict score to −3.7.
- In the Claude.ai and ChatGPT rows, at most nine answers per row are second attempts: the first attempt had read an
  output file an earlier run left in the library, or stopped at a connector sign-in.
- A configuration is listed once all 150 of its answers are graded; the others are added when their grading ends.

The assistants do not report token use, so their rows show none. Per-question grades are published for the 25 open
questions only; for the 125 held-out questions only aggregates are. `data/leaderboard.parquet` holds the current
46-configuration v2.1 Strict (−1) leaderboard; `data/results.parquet` holds the earlier 103-question baseline (v1,
earlier grader) and is not comparable with this table.

**Browser timeout retries.** Across 150 questions, Gemini Business with native Google Drive scored **67 Strict (−1)** (`72.3` no-penalty) on the first attempt and **69.7 Strict (−1)** (`77.7` no-penalty; `76` no-penalty held-out) with one 10-minute timeout retry. Of 24 retries, 13 returned a response within 10 minutes, 8 earned credit, and 11 timed out again. The retries added 3.36 hours to the 11.83 hours spent on first attempts (15.19 hours summed across questions). The leaderboard shows the first-attempt score. [Retry scorecard](data/scorecards/v2.1/rubric/gemini-business-neon-drive-v21-timeout-retry.json)

**One-hour Drive diagnostic.** All 11 questions that timed out twice received a third attempt with a one-hour deadline. Gemini returned 10 responses (1 correct, 4 partial, 5 wrong) and ended one chat with an error. Nine replies were observed after ten minutes; none reached the one-hour cap. Combining those outcomes with the other 139 grades gives **65.3 Strict (−1)** (`78` no-penalty; 5 wrong answers offset the 3 points gained) in this unranked diagnostic. [Diagnostic scorecard](data/scorecards/v2.1/diagnostics/gemini-business-neon-drive-one-hour.json)

The [Gemini Business + Drive rubric scorecard](data/scorecards/v2.1/rubric/gemini-business-neon-drive-v21.json) includes the aggregate results and grades for the 25 open questions.

The November 28 Gemini 4 Neon run with native Google Drive scored **72 points overall** and **69.2 points on the 125 held-out questions** under the earlier holistic grading protocol. One grade is pending human review. [Archived v2.1 scorecard](data/scorecards/v2.1/holistic/gemini-business-neon-drive-v21.json)

## Quick start

```bash
pip install pandas pyarrow
python scripts/download_documents.py --out ./library      # about 11 GB from nasa.gov, checks sha256
```

```python
import pandas as pd
questions = pd.read_parquet("data/questions.parquet")      # 150 questions; answers for the 25 open ones
documents = pd.read_parquet("data/documents.parquet")      # raw library manifest (9,832 files, no text/types)
```

Or with the Hugging Face `datasets` library:

```python
from datasets import load_dataset
questions = load_dataset("baliseai/paper-trail", "questions", split="test", revision="v2.1.0")
```

## Run your own system

```bash
cp scripts/adapters/example_adapter.py scripts/adapters/my_adapter.py    # fill in answer()
python scripts/run_custom.py --system-id my-system --adapter scripts/adapters/my_adapter.py --split open
python scripts/grade_open.py runs/my-system.json --judge anthropic:claude-opus-5-5
```

`run_custom.py` sends each question to your code once, in a fresh process, stops it at one hour, and checkpoints to
`runs/my-system.json`; rerun the command to resume. Not in Python? Use `--command "./my-agent"`: the question arrives
as JSON on stdin and the answer goes to stdout.

`grade_open.py` scores your 25 open answers against the published ones with a language-model judge (`anthropic:<model>`,
`openai:<model>` for any OpenAI-compatible service, or `command:<program>`). Repeat `--judge` to use several. It is your
own estimate; leaderboard scores come from the held-out questions.

When the open questions look right, drop `--split open` to run all 150, then check the file with
`python scripts/validate_submission.py runs/my-system.json`.

### Optional reference harnesses (Mastra & Stirrup + MCP)

If you are evaluating a **content / context layer** or a **model** and do not want to build an agent loop from scratch, two open reference harnesses are included (full web guide at [baliseresearch.com/paper-trail/run/](https://baliseresearch.com/paper-trail/run/)):

- **Mastra + MCP (TypeScript / Vercel AI SDK — recommended, faster & leaner):** [`scripts/harnesses/mastra/`](scripts/harnesses/mastra/README.md) — plug-and-play `mcp.json` via `@mastra/mcp`, native prompt caching (`78–91%` cache hit rate), `33–38 s` median latency, and 3 published Mastra leaderboard anchors (`46.3` Pinecone RAG, `65.0` Workspace + Pinecone, `93.0` Vertesia).
- **Stirrup + MCP (Python / LiteLLM — built-in `code_exec` & `view_image`):** [`scripts/harnesses/stirrup/`](scripts/harnesses/stirrup/README.md) — Python-native, supports any read-only MCP server via `mcp.json`, includes Stirrup's local `code_exec` + `view_image` scratchpad, and tracks `cached_input_tokens`.

Both delegate orchestration to `scripts/run_custom.py` and share identical `mcp.json` and `--allow-tools`/`--disallow-tools` flags. Holding the harness fixed isolates the backend and/or model rather than benchmarking a custom harness; teams benchmarking their own agent harness should plug directly into `scripts/run_custom.py`.

```bash
# Mastra + MCP quickstart (recommended):
cd scripts/harnesses/mastra && pnpm install && cd ../../..
npx tsx scripts/harnesses/mastra/mastra_mcp.ts list-tools \
  --mcp-config scripts/harnesses/mastra/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*"

npx tsx scripts/harnesses/mastra/mastra_mcp.ts run \
  --system-id my-backend-mastra-medium \
  --system scripts/harnesses/mastra/system.json \
  --mcp-config scripts/harnesses/mastra/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*" \
  --model anthropic/claude-opus-5-5 --effort medium \
  --split open --workers 4
```

## Rules

1. **Build the library.** Load the 9,832 files with the folder structure as listed, into whatever your system reads
   from. Leave out nothing and add nothing.
2. **Ask each question exactly as written**, typos included. Use a fresh chat for each browser attempt. A browser assistant may retry once only when the first attempt times out. Keep the prompt, model, sources, settings and per-attempt deadline identical. Give no follow-up or human help.
3. **Answer from the library.** Web search and general knowledge do not count as sources.
4. **Treat today as November 23, 2026.**
5. **Time limits and attempts.** API and CLI runs get one hour (3,600 s) per question. Browser assistants use a 10-minute (600 s) per-attempt cap (with a one-hour diagnostic check noted on Gemini Business); a timeout followed by one retry can use up to 20 minutes. Report first-attempt and retry-inclusive scores, recovered timeouts, and total time spent across attempts. A second timeout scores as no answer. Record input and output tokens when available.

Each question has a private rubric of atomic criteria, and the grade is computed from the criteria by a fixed rule
(details and the exact judge prompt in [GRADING.md](GRADING.md)):

| Grade | Strict (−1) points | Rule |
|---|--:|---|
| Correct | +1 | Every core and every required criterion met, and no statement that makes it wrong. Counts and totals within about 10% of an accepted figure are accepted. |
| Partial | +0.5 | Anything between correct and wrong: at least half the core facts, but something required missing or off. |
| No answer | 0 | Empty, timed out, or only says it could not find or do it, with no criterion met. |
| Wrong | −1 | States something that makes the answer wrong, or meets fewer than half of the core facts. (0 under the no-penalty score.) |

## Ingestion rules

Every system starts from the raw library: the 9,832 files and their folder paths, as `scripts/download_documents.py`
fetches them. Classifying documents, running OCR, extracting metadata values, and indexing must be done automatically
by the system, never set or corrected on documents by hand.

**Not allowed**

- Setting, editing, or correcting metadata values on any document by hand.
- A person typing, retyping, labeling, or tagging documents, one at a time or in bulk (for example by folder or by a
  list of files).
- Using the questions, the published answers, or any knowledge of the answers to tune schemas, extraction, or prompts.

**Allowed**

- Defining or editing **document types and schemas** (content types, fields, field types, and extraction instructions),
  either via a setup agent or authored by a person (just as an enterprise ECM administrator defines content types for a
  library), provided the schemas are not tuned on the benchmark questions or answers.
- Product settings that are not about individual documents: choosing models, connecting the store, turning on OCR.

Declare how you ingested the library, confirming zero manual document categorization or metadata edits (`no_human_categorization`) and setting `schema_mode` to one of:

- `auto`: schemas were discovered/generated automatically by the system from the raw files (or default un-schematized indexing was used).
- `human_authored`: custom document types/schemas were authored by a person from the raw corpus without consulting benchmark questions or answers.
- `reference`: the system used shared Paper Trail reference schemas rather than discovering or authoring its own.

## Submitting results

1. Run the 150 questions under the rules above. Check your setup on the 25 open questions first.
2. Fill in `submission-template.json`: one entry per question with your answer, the library paths you cited
   (`sources`), the time in seconds and, if your system reports them, input and output tokens. Describe your system
   in the `system` block: the harness and its version, the exact model and its effort setting, the content system
   that holds the library and how the harness searches it. Say how the library was ingested in `system.ingestion`,
   including whether any human categorization was used.
3. Send the file to:

   > **[benchmarks@baliseresearch.com](mailto:benchmarks@baliseresearch.com)**

   Please do not open a pull request or an issue with your answers: they would make the held-out answers public.
   Questions about the benchmark are welcome as GitHub issues.

We grade the held-out answers with the same rubric grader and add your system to the leaderboard with its scores and
tokens. Your answers stay private; only the grades are published.

## Repository layout

| Path | What it is |
|---|---|
| `data/questions.parquet` | 150 questions; answer, source files and note for the 25 open ones only |
| `data/documents.parquet` | 9,832 library files: raw path, nasa.gov URL, size, pages, sha256 (no extracted text or pre-assigned types) |
| `data/leaderboard.parquet` | One row per v2.1 configuration (46 systems, Strict −1 primary): run date, agent commit, scores, strict slices, times, tokens, costs |
| `data/reliability-subset.json` | Frozen 30-question balanced Reliability-30 subset (6q × 5 kinds, includes Hardest 11) for multi-trial repeatability testing |
| `data/reliability.parquet` | Multi-trial Reliability-30 aggregates (`Mean ± SD`, `min–max`, `pass^k`, wrong/infra rates, per-kind stability) |
| `data/v2.1-checksums.sha256` | SHA-256 integrity manifest for the spec-frozen `v2.1.0` benchmark artifacts |
| `data/results.parquet` | Legacy v1 per-question grades (23 × 103 baseline, earlier holistic grader; not comparable with v2.1) |
| `data/previously-published.json` | Every question whose answer has been published; none may be held out |
| `submission-template.json` | The 150-question file to fill in and send |
| `scripts/download_documents.py` | Rebuilds the library from nasa.gov and checks every file |
| `scripts/run_custom.py` | Runs the 150 questions (or `--suite reliability-30 --trials 5`) through your own code or program and writes the submission file |
| `scripts/harnesses/mastra/` | First-class TypeScript Mastra + MCP reference harness (native prompt caching, faster/leaner) via `run_custom.py` |
| `scripts/harnesses/stirrup/` | Optional Python Stirrup + MCP reference harness (built-in `code_exec` + `view_image`) via `run_custom.py` |
| `scripts/publish_reliability.py` | Aggregates leak-free Reliability-30 scorecards into `docs/data/reliability.json` and `data/reliability.parquet` |
| `scripts/RUNBOOK.md` | Self-contained launch, reliability-30, validation, and artifact rebuild guide |
| `scripts/grade_open.py` | Scores your 25 open answers against the published ones with a language-model judge |
| `scripts/validate_submission.py` | Validates submission JSON schema, IDs and open questions locally |
| `docs/` | The website, served at baliseresearch.com/paper-trail/ |
| `GRADING.md` | Published v2.1 rubric grading protocol and exact judge prompts |
| `CHANGELOG.md` | Version history and score comparability notes across v1 and v2.1 |
| `huggingface/README.md` | The Hugging Face dataset card, with the full description of the library, questions and columns |

The document files themselves are not in this repository: they stay on nasa.gov, where NASA publishes them. The
download script fetches each one and checks its size and sha256.

## License

The question set, grading protocol, grades, leaderboard, and code are released under CC BY 4.0 (scripts under MIT). The documents are public records
published by NASA. NASA does not endorse this benchmark, and the use of NASA documents here implies no endorsement by
NASA of any system measured.

## Citation

```bibtex
@misc{papertrail2026,
  title  = {Paper Trail: Benchmarking Models, Harnesses, and Content Systems on Enterprise Documents},
  author = {{Balise Research}},
  year   = {2026},
  note   = {v2.1.0 (spec frozen), 150 questions over 9,832 public NASA documents},
  url    = {https://github.com/baliseai/paper-trail}
}
```
