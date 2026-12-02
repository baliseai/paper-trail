# Paper Trail Changelog

All notable changes to the Paper Trail corpus manifest, question set, grading protocol, scoring metric, and published leaderboard, grouped by benchmark version.

---

## v2.1 (current, December 2026)

- **Identifiers:** Dataset `v2.1` (150 questions: 25 open, 125 held-out; frozen Hardest 11) | Grader `rubric-v2` (rubrics `2.1-r6`) | Primary metric `Strict (-1)`
- **Comparability:** All `v2.1` `rubric-v2` configurations are directly comparable with one another. Both **Strict (-1)** (`score_wrong_minus1`) and **No-penalty (0)** (`score`) scores are preserved in every JSON, Parquet, and table row. **Not comparable** with `v1.0` holistic 103-question scores.

### Changes in v2.1
- **Amazon Ergo 1.0 added (2026-12-02):** Measured **Amazon Ergo 1.0** (`medium` effort) on the Vertesia Agent System across all 150 v2.1 questions (`72.7 Strict -1` / `78.7 No-penalty`, `77.3` Hardest 11 Strict, `71.6` held-out 125 Strict, `107/22/9/12` C/P/W/N, `287 s` median / `909 s` p90, `1.39M` input / `19.5K` output tokens/q, est. `$0.35/q`, `7` one-hour timeouts, `95.8%` three-judge criterion unanimity), bringing the v2.1 leaderboard to **30 published configurations** across 11 API-model labs.
- **Exhaustive 150-question golden-key verification & `2.1-r6` regrade (2026-12-01):** Re-verified all 150 golden keys and rubrics directly against primary library PDFs/scans and cross-checked agreement terms against NASA's September 30, 2026 public NTAA Registers, reconciling edge cases across `M27`, `P33`, `M43`, `P16`, `M55`, `N1`, `Q7`, `Q13`, `Q15`, `Q19`, `P2`, `P20`, `P44`, `P46`, and syncing open-split reference notes/sources; regraded all 29 prior configurations with complete 3-of-3 judge coverage.
- **Question set & contamination hygiene:** Expanded from 103 to 150 questions (5 open per kind) and replaced 11 prompts whose answers had appeared in earlier published examples (`M2, M33, M37, M44, M52, M53, Q8, Q10, N3, N7, P1`) with **`P48-P58`**. Archived 8 former open examples in `docs/data/archived-open-examples.json`. Synchronized public open key `P46` to the document-verified 34 files (8 GRC + 26 HQ; `40660` marked `Expired`, terminated 4 Jul 2025).
- **Criterion-level three-lab rubric grader (`rubric-v2`):** Replaced holistic 2-judge + tie-breaker grading with atomic criterion checking (`fact`, `value`, `number`, `list`, `contradiction`, plus `not_required` and `gives_up`) across three blind judges (`Claude Opus 5.5`, `GPT 6.2 Sol`, `Gemini 4 Neon`), with numeric ranges, list thresholds, per-criterion majority, and final grades computed strictly in code (`95.0%-98.8%` three-judge criterion unanimity across all 29 rows; median `97.5%`). Aligned the live Cloudflare submission worker (`baliseresearch.com/paper-trail/submit/`) to run the exact `rubric-v2` pipeline.
- **Primary Strict (-1) scoring:** Adopted **Strict (-1)** (`+1` correct, `+0.5` partial, `0` no answer, `-1` wrong; scale `-100` to `+100`) as the primary headline score across the website, README, Hugging Face dataset, and technical report, with exact strict slices (`by_kind_strict`, `hardcore_strict`, `open_split_strict`, `held_out_strict`) and No-penalty (0) kept alongside for reference.
- **Uniform 1-hour limit & transparent run conditions:** Standardized the benchmark cap to **one hour (3,600 s) per question** for both API and browser systems, while documenting historical 600 s browser watcher caps, Gemini Business timeout retries (`67.0` Strict first-attempt; `69.7` with 10-minute retry), and the 11-question one-hour diagnostic (`68.7` Strict; `80.0` no-penalty).
- **Leaderboard, three-layer reporting & Pareto frontier:** Published **30 configurations** across 11 API-model labs, 8 harnesses (including Claude Code over raw Amazon S3, Claude Code + AWS Bedrock KB Retrieval MCP, OpenAI Responses API `file_search`, Gemini Business over Google Drive, and Microsoft 365 Copilot Chat/Cowork), and 7 context layers, reporting `Model`, `Agent / harness`, `Context layer`, `test_method` (`API` / `Browser`), estimated marginal API `cost_per_q_usd`, and a full-stack Cost/Latency Pareto frontier.
- **Independent non-Vertesia API/CLI baselines:** Added **Claude Code over raw Amazon S3** (`Claude Opus 5.5` medium, zero pre-indexing, fresh wiped temp dir per question, **77.3 Strict −1** / **84.0 No-penalty**, `376 s` median / `1,830 s` p90, `785K` input tokens/q, 4 one-hour timeouts), **Claude Code + Amazon Bedrock Knowledge Base (MCP)** (`Claude Opus 5.5` medium, Amazon S3 Vectors, **22.3 Strict −1** / **52.3 No-penalty**), and **OpenAI Responses API `file_search`** (`GPT 6.2 Sol` medium, OpenAI Vector Store, **24.7 Strict −1** / **52.0 No-penalty**), with reproducible baseline scripts in `scripts/baselines/`.
- **Corpus manifest & governance:** Released raw-only 9,832-file public NASA manifest (`data/documents.parquet`, 178,937 pages, 11.2 GB; removed 2 copies of 1 agreement naming a private individual from the 9,834-file measured library) under **Balise Research** (`https://baliseresearch.com/paper-trail/`), plus the v2.1 technical report (`docs/paper-trail-v2.1.pdf`) and automated Hugging Face dataset sync (`baliseai/paper-trail`).

---

## v1.0 (baseline, archived)

- **Identifiers:** Dataset `v1` (103 questions: 20 open, 83 held-out) | Holistic 2-judge + tie-breaker grader | No-penalty (0) primary score
- **Comparability:** Archived in `data/results.parquet` (23 systems x 103 questions = 2,369 rows). **Not comparable** with `v2.1` (different question set and different grader).
- **Frozen Hardest 11:** Defined the `Hardest 11` subset (all 11 held-out) as the questions answered fully correctly by at most 40% of the first 13 measured v1 systems.
