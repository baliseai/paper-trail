---
pretty_name: "Paper Trail: Benchmarking Models, Harnesses, and Content Systems on Enterprise Documents"
license: cc-by-4.0
language:
  - en
task_categories:
  - question-answering
  - text-retrieval
task_ids:
  - document-retrieval
  - open-domain-qa
size_categories:
  - 1K<n<10K
tags:
  - retrieval
  - rag
  - agents
  - enterprise-search
  - document-qa
  - sharepoint
  - agent-harness
  - ecm
  - enterprise-content-management
  - benchmark
  - nasa
configs:
  - config_name: questions
    default: true
    data_files:
      - split: test
        path: data/questions.parquet
  - config_name: documents
    data_files:
      - split: corpus
        path: data/documents.parquet
  - config_name: leaderboard
    data_files:
      - split: v2_1
        path: data/leaderboard.parquet
  - config_name: reliability
    data_files:
      - split: v2_1
        path: data/reliability.parquet
---

# Paper Trail: Benchmarking Models, Harnesses, and Content Systems on Enterprise Documents

Paper Trail asks **150 work questions over 9,832 enterprise documents**: partnership agreements, procurement
contracts, audits, directives, technical reports and old backups. Tasks range from finding a clause to listing all
agreements that meet a condition. The files are public NASA records, so anyone can rebuild the library, and the
reference answers come from the documents themselves.

Each result reports the **agent or harness** that ran, the **model** it used, and the **content or context layer** it read the documents from — spanning content repositories (SharePoint, Google Drive), raw object storage (Amazon S3), vector RAG (Bedrock KB, OpenAI Vector Store, Pinecone Serverless), agent workspaces (Mastra Workspace + Pinecone), and structured context layers (Vertesia, SharePoint + Vertesia).

**Funding and conflicts.** Paper Trail is built and published by Balise, Inc. Vertesia pays for its own runs. Its context layer appears in the Vertesia agent rows, the Mastra + Vertesia row, and assistant rows labeled “SharePoint search + Vertesia context layer”. All rows
were run by Balise. Outside submissions are graded with the same rubric grader.

For the submission format and run rules, see
[Submitting results](#submitting-results-for-the-held-out-set).

- **Version:** `v2.1.0` (**spec frozen** 2026-12-05 — 150 questions over 9,832 public NASA documents; pin `revision="v2.1.0"` for reproducible loads).
- **Changes in v2.1:** P48–P58 replace M2, M33, M37, M44, M52, M53, Q8, Q10, N3, N7, and P1.
  These prompts had answers in previously published material. The [eight former open examples](https://github.com/baliseai/paper-trail/blob/main/docs/data/archived-open-examples.json) remain available for practice.
  Existing runs need fresh answers for P48–P58. Both the leaderboard table below and the `leaderboard` Parquet config report all 46 systems graded on all 150 v2.1 questions with the rubric-v2 grader (ranked by primary Strict −1 score).
- **Reference date:** questions use relative dates. **Treat today as 23 November 2026**: "next quarter" is
  January–March 2027, "this year" is 2026.
- **Held-out set:** 25 open questions (5 per kind) publish their answer and source files; the other 125 keep their
  answers private so scores stay comparable. See [Submitting results](#submitting-results-for-the-held-out-set).
- **Built by:** Balise, Inc., from an evaluation of assistants, agents, and content systems over this library.
- **Interactive site, paper & automated submission:** [baliseresearch.com/paper-trail](https://baliseresearch.com/paper-trail/) · [Technical Report (PDF)](https://baliseresearch.com/paper-trail/paper-trail-v2.1.pdf) · [Changelog](https://github.com/baliseai/paper-trail/blob/main/CHANGELOG.md) · [Submit & grade](https://baliseresearch.com/paper-trail/submit/) · [GitHub](https://github.com/baliseai/paper-trail).

## What is in this repository

| Config | Split | Rows | What it holds |
|---|---|--:|---|
| `questions` (default) | `test` | 150 | Every v2.1 question, its kind, open/held-out flag, difficulty, and the answer and source files for the 25 open ones |
| `documents` | `corpus` | 9,832 | Raw library manifest: path, folder, subfolder, title, source collection, nasa.gov source URL, size, pages, sha256 (no extracted text or pre-assigned types) |
| `leaderboard` | `v2_1` | 46 | One row per measured v2.1 configuration (150 questions, rubric-v2 grader, Strict −1 primary): run date, agent commit, agent/harness, model, content/context layer, test method, Strict (−1) and no-penalty scores (overall, by kind, Hardest 11, open, held-out 125), latency, tokens, and estimated public API cost/q |
| `reliability` | `v2_1` | 11 | Additive **Reliability-30** multi-trial variance tier (11 frontier configurations × 30 balanced questions × 10 independent trials = 3,300 graded runs): Strict Mean ± SD, min/max floor, `pass^k` (`k=1, 5, 10`), exact `pass¹⁰`, flip rate, category stability (Kinds 1–5 + Hardest 11), latency, and tokens |

Other files:

- `data/reliability-subset.json` freezes the balanced 30-question subset (6 questions per kind, including all Hardest 11) used by the additive Reliability-30 tier.
- `scripts/download_documents.py` rebuilds the library, file by file, from NASA's servers (see
  [The document files](#the-document-files)).
- `scripts/run_custom.py` runs the questions through your own system and writes the submission file (`--suite reliability-30 --trials 5` runs the multi-trial tier);
  `scripts/grade_open.py` scores your 25 open answers against the published ones; `scripts/validate_submission.py` validates submission JSON before upload.
- `submission-template.json` is the file to fill in to submit results.
- `GRADING.md` publishes the exact v2.1 rubric grading protocol and judge prompts.

```python
from datasets import load_dataset

questions = load_dataset("baliseai/paper-trail", "questions", split="test")
documents = load_dataset("baliseai/paper-trail", "documents", split="corpus")
leaderboard = load_dataset("baliseai/paper-trail", "leaderboard", split="v2_1")
reliability = load_dataset("baliseai/paper-trail", "reliability", split="v2_1")
```

## The library

One document library in a single folder tree, filed the way real teams file things. In the measured runs it was a
SharePoint library, also synced into Vertesia; any store your system reads from works. The measured runs used 9,834 files; the
public list leaves out the two copies of one agreement with a private individual (no question depends on it).

| Top-level folder | Files | Source | Notes |
|---|--:|---|---|
| `Agreements/` | 2,015 | NASA Space Act Agreements and international agreements (nasa.gov) | `Active/<center>`, `Expired`, `Umbrella and annexes`, `Interagency`, `International`, and a `_To file` folder of unfiled and misfiled agreements |
| `Audit/` | 799 | NASA Office of Inspector General (oig.nasa.gov) | Audit and inspection reports |
| `Policy and guidance/` | 350 | NASA directives (nodis3.gsfc.nasa.gov) | NPD, NPR and OPD directives; one saved HTML page |
| `Procurement/` | 477 | NASA FOIA reading room (nasa.gov) | Redacted contracts and modifications |
| `Technical Reports/` | 5,500 | NASA Technical Reports Server (ntrs.nasa.gov) | By center and decade, 1958–2005 |
| `Old shared drive/` | 691 | NTRS and Space Act Agreements | Backups of agreements under other names (131 byte-identical renamed copies), old scans, and 168 TIFF/JPEG page images made from NTRS PDFs |
| **Total** | **9,832** | | about 11.2 GB and 178,937 pages |

How it was assembled:

- **Agreements** are NASA's published Space Act Agreements (domestic and international) and interagency
  agreements, placed in folders by status and center, including deliberately realistic filing errors (agreements in
  another center's folder, annexes away from their umbrella, a `_To file` folder).
- **Technical reports** come from the NTRS API, filtered to distribution `PUBLIC`, copyright
  `GOV_PUBLIC_USE_PERMITTED`, with no third-party, contractor or publisher material and no contractor reports.
- **Old shared drive** holds renamed backups of agreements (`agreements_backup_2019`, `Desktop backup`) and NTRS
  scans, some converted to bilevel TIFF (200 dpi, Group 4) or greyscale JPEG page images (150 dpi) so that
  reading them needs text recognition.
- **Agreements with private individuals** (for example Soyuz travel documents and agreements naming a person as the
  partner) were left out when the library was built; the one that remained in the measured library is left out
  of this list, with its backup copy.

## The questions

The current set has 150 questions in five kinds. The hardest eleven ("hardcore") are the questions that at most 40% of the first 13
measured systems answered correctly; the subset is frozen so it does not move as systems are added. All eleven are
held out.

| Kind | Name | Questions | Open | Hardcore (v1) |
|--:|---|--:|--:|--:|
| 1 | Find a document or a fact | 25 | 5 | 0 |
| 2 | Read a clause | 25 | 5 | 1 |
| 3 | Count, list or total | 40 | 5 | 6 |
| 4 | Across libraries | 27 | 5 | 1 |
| 5 | Find, then act | 33 | 5 | 3 |
| | **Total** | **150** | **25** | **11** |

The 25 open questions (five per kind) include answers and source paths for checking a submission.

`questions` columns: `id`, `kind`, `kind_name`, `question` (exactly as typed, typos included), `split`
(`open` / `held-out`), `difficulty` (`hardcore` / `standard`), `hardcore`, `solved_by` (for open questions only: how many of the 46 published v2.1 configurations answered it fully correctly; null for held-out) and `solved_of` (46 for open; null for held-out); for open questions only, `answer`, `source_files` (library paths) and `answer_note` (an ambiguity the grader allowed for, when there is one). These fields are empty/null for every held-out question.

## How to run it

1. **Build the library.** Load the 9,832 files with the folder structure as listed. Leave out nothing and add
   nothing.
2. **Ask each question exactly as written**, typos included. Use a fresh chat for each browser attempt. A browser assistant may retry once only when the first attempt times out. Keep the prompt, model, sources, settings and per-attempt deadline identical. Give no follow-up or human help.
3. **Answer from the library.** Web search and general knowledge do not count as sources.
4. **Treat today as 23 November 2026.**
5. **Record both attempts.** The standard limit is one hour. For browser comparisons, declare a common per-attempt limit in advance. With a 10-minute limit, a timeout followed by one retry can use up to 20 minutes. Report first-attempt and retry-inclusive scores, recovered timeouts, and total time spent across attempts. A second timeout scores as no answer. Record input and output tokens when available.

## Ingestion rules

Every system starts from the raw library: the 9,832 files and their folder paths, as `scripts/download_documents.py`
fetches them. Classifying documents, running OCR, extracting metadata values, and indexing must be done automatically
by the system—never set or corrected on documents by hand.

**Not allowed**

- Setting, editing, or correcting metadata values on any document by hand.
- A person typing, retyping, labelling, or tagging documents—one at a time or in bulk (for example by folder or by a
  list of files).
- Using the questions, the published answers, or any knowledge of the answers to tune schemas, extraction, or prompts.

**Allowed**

- Defining or editing **document types and schemas** (content types, fields, field types, and extraction instructions),
  either via a setup agent or authored by a person—just as an enterprise ECM administrator defines content types for a
  library—provided the schemas are not tuned on the benchmark questions or answers.
- Product settings that are not about individual documents: choosing models, connecting the store, turning on OCR.

Declare how you ingested the library—confirming zero manual document categorization or metadata edits (`no_human_categorization`) and setting `schema_mode` to one of:

- `auto` — schemas were discovered/generated automatically by the system from the raw files (or default un-schematized indexing was used).
- `human_authored` — custom document types/schemas were authored by a person from the raw corpus without consulting benchmark questions or answers.
- `reference` — the system used shared Paper Trail reference schemas rather than discovering or authoring its own.

## How answers are graded

Each question has a private rubric of atomic criteria: the core facts that make an answer right, what a complete
answer must also contain, the statements that make it wrong, and the things that are explicitly not required. Three
judges from three labs (Claude Opus 5.5, GPT 6.2 Sol and Gemini 4 Neon) check every criterion on every answer; no
judge gives an overall grade. Numbers and list counts are checked in code against accepted ranges. The grade is then
computed by a fixed rule:

| Grade | Strict (−1) points | Rule |
|---|--:|---|
| Correct | +1 | Every core and every required criterion met, and no statement that makes it wrong. Counts and totals within about 10% of an accepted figure are accepted. |
| Partial | +0.5 | Anything between correct and wrong. |
| No answer | 0 | Empty, timed out, or only says it could not find or do it, with no criterion met. |
| Wrong | −1 | A statement that makes it wrong is present, or fewer than half of the core facts are met. |

The primary **Strict (−1) score** (`score_wrong_minus1`) deducts one full point for every wrong answer (scale −100 to +100), so honest abstention (`0`) beats confident error (`−1`). The **No-penalty (0)** score (`score`) is also published alongside it for reference. The full protocol, measured stability, and exact judge prompt are in [GRADING.md](https://github.com/baliseai/paper-trail/blob/main/GRADING.md). The rubrics, gold answers of the held-out questions, and grader notes stay private.

The answer key was rebuilt from the documents actually loaded in the library, not from NASA's public registers: where
the register and the files disagree, the files win.

## Leaderboard

Scores out of 100 on all 150 questions of v2.1, rubric grader. C / P / W / N = correct / partial / wrong / no answer.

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
  searches them there. Only the model (or reasoning effort) changes between these rows (24 at medium effort including Gemini Helium, Mistral 5 Flash, Muse Glimmer 1.5, and GPT 6.3 Astra; 3 at high effort — GLM 5.4, Qwen4 35B-A3B, and Muse Glimmer 1.5 — plus Muse Wonder 1.0 and Muse Spark 1.3 at default effort; pinned commits `8a241c498c` on 2026-12-19/22 and `d02c873037` on 2026-12-12, with each row's exact run date shown above).
- **Mastra** on three backends (same `@mastra/core` harness and `Claude Opus 5.5` medium; reproducible scripts in `scripts/baselines/mastra-pinecone/`): **Pinecone Serverless** (*vector RAG*, 391,421 vectors, `text-embedding-3-small`), **Mastra Workspace + Pinecone** (*agent workspace + vector store*, adding read-only `LocalFilesystem` tools), and **Vertesia context layer** (*structured context layer*, via official `@vertesia/client` read-only tools).
- An assistant (**Claude.ai**, **ChatGPT**, Microsoft 365 **Copilot Chat** or **Copilot Cowork**) on
  **SharePoint search + Vertesia index**: the documents stay in a SharePoint library. The assistant keeps its own
  SharePoint search and also gets a search tool over Vertesia's index of the same library, the index the agent rows
  use, through a connector, app or plugin.
- The same assistants on **SharePoint search** alone: only their own SharePoint search.
- **Gemini Business** used Gemini 4 Neon and native **Google Drive search** in a fresh chat per question. The shared drive held all 9,832 release files. Web search and the Vertesia connector were off.

**Run conditions.** A browser assistant may retry a question once if its first attempt times out. All other questions get one attempt. The original browser runs used a 600-second cap. Gemini Business reached it on 24 first attempts. Copilot's model is `Auto`: Copilot picks it and does not say which one answered. Copilot Chat +
Vertesia was run with the Vertesia search skill attached by hand in every chat (without it Copilot did not call
Vertesia), and Copilot used Vertesia in 133 of the 150 answers; Copilot Cowork + Vertesia used it in 140 of the 150.
Copilot Cowork alone gave no answer on 112 of the 150 questions because its file search found nothing. In the
Claude.ai and ChatGPT rows, at most nine answers per row are second attempts: the first attempt had read an output
file an earlier run left in the library, or stopped at a connector sign-in. A configuration is listed once all 150 of
its answers are graded.

**Browser timeout retries.** Across 150 questions, Gemini Business with native Google Drive scored **67.0 Strict (−1)** (`72.3` no-penalty) on the first attempt and **69.7 Strict (−1)** (`77.7` no-penalty; `76.0` no-penalty held-out) with one 10-minute timeout retry. Of 24 retries, 13 returned a response within 10 minutes, 8 earned credit, and 11 timed out again. The retries added 3.36 hours to the 11.83 hours spent on first attempts (15.19 hours summed across questions). The leaderboard shows the first-attempt score. [Retry scorecard](https://github.com/baliseai/paper-trail/blob/main/data/scorecards/v2.1/rubric/gemini-business-neon-drive-v21-timeout-retry.json)

**One-hour Drive diagnostic.** All 11 questions that timed out twice received a third attempt with a one-hour deadline. Gemini returned 10 responses (1 correct, 4 partial, 5 wrong) and ended one chat with an error. Nine replies were observed after ten minutes; none reached the one-hour cap. Combining those outcomes with the other 139 grades gives **65.3 Strict (−1)** (`78.0` no-penalty) in this unranked diagnostic. [Diagnostic scorecard](https://github.com/baliseai/paper-trail/blob/main/data/scorecards/v2.1/diagnostics/gemini-business-neon-drive-one-hour.json)

**Tokens & estimated cost.** Tokens are measured for API-instrumented runs (`Vertesia agent`) from platform records of each run. Input tokens include cached prompt reads (`cached_input_per_q`), and output includes thinking tokens. Browser-run assistants (`Claude.ai`, `ChatGPT`, `Gemini Business`, `Copilot`) do not expose token counts. On [baliseresearch.com/paper-trail/#frontier](https://baliseresearch.com/paper-trail/#frontier), we also compute transparent per-question cost estimates from measured fresh input, cached read, and output tokens at public API list prices (as of 2 December 2026) and plot the full-stack Pareto frontier across cost, tokens, and latency.

## Leaderboard Parquet schema (`v2_1`)

`leaderboard` columns: `rank`, `id`, `name`, `harness_label`, `harness_short`, `test_method` (`API` / `Browser`), `model_label`, `reasoning_effort`, `content_system`, `context_layer`, `retrieval`, `n_questions`, `score_wrong_minus1` (primary Strict −1 score), `score` (no-penalty 0-wrong score), `correct`, `partial`, `wrong`, `no_answer`, `strict_kind1_find` … `strict_kind5_act`, `score_kind1_find` … `score_kind5_act`, `hardcore_strict`, `open_split_strict`, `held_out_strict`, `hardcore`, `open_split`, `held_out`, `criterion_unanimity_pct`, `median_s`, `p90_s`, `time_limit_s`, `timeouts`, `input_tokens_per_q`, `cached_input_per_q`, `output_tokens_per_q`, `steps_mean`, `tool_calls_mean`, `cost_per_q_usd`, `cost_per_correct_usd`, `pareto_cost`.

## Reliability-30 multi-trial variance (`reliability`, `v2_1`)

A single benchmark run hides stochastic variance. The additive **Reliability-30** tier runs each configuration independently **10 times** across the frozen balanced 30-question slice (`data/reliability-subset.json`, 6 questions per kind including all Hardest 11) under the same read-only 1-hour rules and `v2.1-r6` three-lab rubrics (**3,300 graded runs** across 11 frontier configurations, without altering the spec-frozen `v2.1.0` 150-question leaderboard). Interactive charts are on [baliseresearch.com/paper-trail/#reliability](https://baliseresearch.com/paper-trail/#reliability).

| # | Model (Vertesia agent · medium) | Strict Mean ± SD | Min–Max | Wrong / 300 | E[pass⁵] | Exact pass¹⁰ | Flips / 30 | Median (s) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Gemini 4 Hydrogen | **98.3 ± 2.1** | 93.3–100.0 | 0 | 90.4% | 83.3% (25/30) | 5 | 162 |
| 2 | Gemini 4 Neon | **97.2 ± 2.4** | 93.3–100.0 | 0 | 88.3% | 80.0% (24/30) | 6 | 160 |
| 3 | Claude Fable 5.2 | **96.7 ± 3.0** | 91.7–100.0 | 0 | 84.0% | 73.3% (22/30) | 8 | 80 |
| 4 | Claude Opus 5.5 | **95.0 ± 2.2** | 91.7–98.3 | 0 | 82.0% | 73.3% (22/30) | 7 | 64 |
| 5 | MiniMax M4 | **94.2 ± 5.0** | 83.3–100.0 | 3 | 78.6% | 66.7% (20/30) | 10 | 133 |
| 6 | Qwen 4 Max | **91.8 ± 4.9** | 81.7–98.3 | 3 | 74.3% | 60.0% (18/30) | 12 | 108 |
| 7 | GPT 6.2 Sol | **91.3 ± 2.1** | 88.3–95.0 | 0 | 77.0% | 70.0% (21/30) | 7 | 67 |
| 8 | Mistral Large 4.0 | **89.2 ± 5.2** | 81.7–96.7 | 5 | 71.2% | 63.3% (19/30) | 11 | 188 |
| 9 | DeepSeek V4.1 Flash | **87.0 ± 5.2** | 75.0–93.3 | 5 | 72.7% | 63.3% (19/30) | 11 | 82 |
| 10 | Claude Sonnet 5.5 | **86.5 ± 5.4** | 76.7–91.7 | 10 | 71.7% | 63.3% (19/30) | 11 | 44 |
| 11 | Amazon Ergo 1.0 | **86.2 ± 6.0** | 78.3–95.0 | 7 | 61.5% | 43.3% (13/30) | 17 | 101 |

`reliability` columns: `rank`, `id`, `model_label`, `harness_short`, `reasoning_effort`, `context_layer`, `n_questions`, `trials_per_question`, `total_runs`, `strict_mean`, `strict_sd`, `strict_min`, `strict_max`, `no_penalty_mean`, `no_penalty_sd`, `correct`, `partial`, `wrong`, `no_answer`, `pass1_pct`, `pass5_pct`, `pass10_pct`, `pass_all_exact`, `pass_all_exact_pct`, `flips`, `flip_rate_pct`, `timeouts`, `infra_errors`, `infra_error_rate_pct`, `median_s`, `p90_s`, `input_tokens_per_q`, `cached_input_per_q`, `output_tokens_per_q`, `kind1_mean`, `kind1_sd` … `kind5_mean`, `kind5_sd`, `hardcore_mean`, `hardcore_sd`.

## Submitting results for the held-out set

1. Build the library and run the 150 questions under the rules above. Check your setup on the 25 open questions first (`scripts/grade_open.py` and `scripts/validate_submission.py`).
2. Fill in `submission-template.json`: one entry per question with your answer, the library paths you cited (`sources`), the time taken in seconds and, if your system reports them, input/cached/output tokens. Describe your system in the `system` block (`harness`, `model`, `reasoning_effort`, `content_system`, `retrieval`, `run_date`) and attest zero manual document categorization in `system.ingestion`.
3. Submit online or by email:

   - **Automated blind grader (recommended):** **[baliseresearch.com/paper-trail/submit/](https://baliseresearch.com/paper-trail/submit/)** — sign in with GitHub to upload in the browser or mint an Agent API token (`pt_tok_...`) to submit via `POST /api/paper-trail/submissions`. Runs the exact v2.1 rubric grader (Haiku 5.5 injection screen + 3 blind judges checking atomic criteria + deterministic rule).
   - **Email:** **[benchmarks@baliseresearch.com](mailto:benchmarks@baliseresearch.com)**

   Please do not open a pull request or an issue with your answers: posting answers publicly would reveal the held-out set. Questions about the benchmark are welcome as GitHub issues.

Your answers stay private; only aggregate held-out scores and open-split grades are returned. Interactive site and code:
[baliseresearch.com/paper-trail](https://baliseresearch.com/paper-trail/) · [github.com/baliseai/paper-trail](https://github.com/baliseai/paper-trail) · [huggingface.co/datasets/baliseai/paper-trail](https://huggingface.co/datasets/baliseai/paper-trail).

```json
{
  "system": {"name": "…", "harness": "…", "harness_version": "…", "model": "…", "reasoning_effort": "…",
             "content_system": "…", "retrieval": "…", "run_date": "2026-11-23",
             "ingestion": {"no_human_categorization": true, "description": "…"}},
  "answers": [
    {"id": "P42", "answer": "…", "sources": ["Agreements/Active/HQ/38787_38787_UmbrellaPWW_7_18_23_FINAL_FOR_SIGNATURE.pdf"],
     "seconds": 54, "input_tokens": 47000, "output_tokens": 1800}
  ]
}
```

## The document files

**This repository ships the document list, not the files.** Each row of `documents` gives the library path, the
public nasa.gov URL the file came from, its size, page count and, for every file outside `Technical Reports/`, its
sha256. `scripts/download_documents.py` downloads every file from NASA, writes it under the same path, checks size
and hash, and renders the 168 converted scan images again from their NTRS PDFs:

```bash
pip install pandas pyarrow
python scripts/download_documents.py --out ./library
```

Why the files are not included:

- **Size.** The library is about 11.2 GB (5.9 GB of it technical reports), compared with about 1.1 MB for its manifest.
- **Provenance.** NASA stays the publisher of record, and anyone can check each file against its source.
- **Third-party material.** Works of the US federal government are generally not subject to copyright in the United
  States (17 U.S.C. § 105), but several collections carry material NASA did not write: agreements are signed with
  partners and show their names, logos and signatures; Inspector General reports attach company and agency response
  letters; FOIA contracts contain contractor text. Linking to NASA's own copies avoids redistributing that material
  in bulk. (The technical reports were filtered to NTRS's `GOV_PUBLIC_USE_PERMITTED` with no third-party or
  contractor material.)

The catch is link rot: NASA retires older Space Act Agreement links in batches, so some URLs may stop resolving. The
script lists every failure in `_download-report.json`; the sha256 values let anyone confirm that a copy found
elsewhere is the same file.

**No pre-extracted text or types.** `data/documents.parquet` (~1.1 MB) intentionally ships only raw file metadata and
`nasa.gov` source URLs—no extracted text and no automatic content-type classification. Every tested system must
download and ingest the raw files (PDFs, HTML, TIFFs, JPEGs) on its own.

`documents` columns: `id`, `path`, `folder`, `subfolder`, `name`, `title` (the NTRS title for NTRS documents,
otherwise the file name), `title_from`, `source`, `source_url`, `ntrs_id`, `bytes`, `pages`, `sha256`, `derived`
(`renamed copy` / `converted image`), `note`.

## Limitations

- **Run-to-run variance.** The full 150-question leaderboard uses a single run per question (treat differences of a point or two as ties). To measure consistency directly, the additive `reliability` (`Reliability-30`) tier runs 10 independent trials across 30 balanced questions (`3,300` graded runs across 11 frontier configurations).
- **One library, one domain.** US government agreements, contracts, audits, directives and technical reports, in English. Results may not transfer to other document collections or languages.
- **Automated rubric grading.** Three independent models from three labs check every atomic criterion and a fixed rule computes the grade (98–99.8% criterion unanimity; at most 1 grade flip across 150 questions on independent re-grading). Held-out rubrics and answers stay private so scores remain uncontaminated.
- **Fixed date.** Answers about what is active, expiring or due depend on the reference date of 23 November 2026.
- **Browser vs API instrumentation.** Under v2.1.0, every system (API and browser) gets a uniform 1-hour (`3,600 s`) limit per question (earlier browser runs used a 600-second watcher cap and never hit it except Gemini Business). Browser-run assistants (`Claude.ai`, `ChatGPT`, `Gemini Business`, `Copilot`) do not expose token counts, and consumer assistant products can change behaviour without notice.
- **Conflict of interest.** Paper Trail is published by Balise, Inc.; Vertesia pays for its own runs and its index or agent appears in 29 of the 39 published rows. Every configuration is graded blind with the exact same rubric grader, and outside submissions follow the same protocol.
- **Link rot.** Some nasa.gov source URLs may stop resolving over time (see above).

## Licence

The question set, rubric protocol, public grades, leaderboard and this card are released under CC BY 4.0; scripts are released under MIT. The documents are public records published by NASA; see [The document files](#the-document-files) for their status. NASA does not endorse this benchmark, and the use of NASA documents here implies no endorsement by NASA of any system measured.

## Citation

```bibtex
@misc{papertrail2026,
  title  = {Paper Trail: Benchmarking Models, Harnesses, and Content Systems on Enterprise Documents},
  author = {{Balise Research}},
  year   = {2026},
  note   = {v2.1, 150 questions over 9,832 public NASA documents},
  url    = {https://baliseresearch.com/paper-trail/}
}
```
