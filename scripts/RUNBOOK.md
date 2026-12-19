# Paper Trail Benchmark Runbook (Self-Contained Launch Guide)

Use this runbook from any fresh terminal or OpenCode session in this repository to run, resume, and validate the full **150-question** Paper Trail v2.1 matrix.

> **Never commit `runs/` or any private gold-key files.** Both `runs/` and `*PRIVATE*` are in `.gitignore` so held-out answers cannot leak into git.

---

## 1. Benchmark Rules & Standard Settings

- **Questions:** 150 questions in `docs/data/questions.json` (`25` open, `125` held-out). Ask every question **verbatim** (typos included).
- **Updating a v2 run:** P48–P58 require fresh answers. Reuse answers for the 139 surviving IDs when the configuration and run conditions match. Preserve the original submission and use the current template for the updated run.
- **Reference date:** `Treat today as 23 November 2026.`
- **Standard effort:** **`medium`** across all models/harnesses for apples-to-apples comparison.
- **Web search:** **OFF** everywhere. Answer strictly from the 9,832-file library.
- **Time limit.** The standard limit is 3,600 seconds. Declare the browser per-attempt deadline before starting. Browser timeouts qualify for one retry under the Track B and C procedure below.
- **Ingestion rules:** Defining/editing document schemas ahead of evaluation (without tuning on questions/answers) is **allowed**. Declare `schema_mode: "auto"` (system auto-discovered schemas or default un-schematized indexing), `"human_authored"` (custom schemas authored from the raw corpus), or `"reference"` (shared Paper Trail reference schemas). Setting/editing per-document metadata or manually categorizing/retyping documents by hand or in bulk is **not allowed** (`no_human_categorization: true`).

---

## 2. Track A · Vertesia Studio General Agent (`sys:GeneralAgent` via CLI)

`scripts/run_vertesia.py` is fully resumable: it checkpoints after every completed question into `./runs/<system-id>.json`. Re-running the same command automatically skips completed IDs.

Discover available environments and inference profiles first:

```bash
vertesia -p <PROFILE> envs
vertesia -p <PROFILE> inference-profiles list
```

### Standard `medium`-effort 150-question runs

```bash
# 1. GPT 6.2 Sol (medium is default)
python3 scripts/run_vertesia.py \
  --system-id studio-gpt-6.2-sol-medium-v2 \
  --name "Vertesia agent · GPT 6.2 Sol medium" \
  --profile <PROFILE> \
  --env <OPENAI_ENV_ID> --model gpt-6.2-sol --effort medium \
  --workers 5

# 2. Claude Opus 5.5 (medium is default)
python3 scripts/run_vertesia.py \
  --system-id studio-claude-opus-5.5-medium-v2 \
  --name "Vertesia agent · Claude Opus 5.5 medium" \
  --profile <PROFILE> \
  --env <BEDROCK_ENV_ID> \
  --model arn:aws:bedrock:us-east-1:<ACCOUNT_ID>:inference-profile/global.anthropic.claude-opus-5-5 \
  --effort medium --workers 4

# 3. Gemini 4 Neon (create an explicit medium-effort inference profile first!)
vertesia -p <PROFILE> inference-profiles create \
  '{"name":"Paper Trail Gemini 4 Neon Medium","environment":"<VERTEX_ENV_ID>","model":"locations/global/publishers/google/models/gemini-4-neon","model_options":{"effort":"medium"}}'

python3 scripts/run_vertesia.py \
  --system-id studio-gemini-4-neon-medium-v2 \
  --name "Vertesia agent · Gemini 4 Neon medium" \
  --profile <PROFILE> \
  --inference-profile <GEMINI_MEDIUM_PROFILE_ID> \
  --model locations/global/publishers/google/models/gemini-4-neon \
  --effort medium --workers 3
```

Quick smoke test on 6 representative v2 tasks (`--ids`):

```bash
python3 scripts/run_vertesia.py \
  --system-id smoke-test \
  --name "Smoke test" \
  --profile <PROFILE> --env <OPENAI_ENV_ID> --model gpt-6.2-sol --effort medium \
  --ids P6,P7,P15,P18,P38,P42 --workers 4
```

---

## 3. Track B & C · Web Assistants (Browser Automation)

Always isolate each run in a **dedicated Project folder** (or `Temporary chat` in Copilot Chat) so all 150 chats can be archived or deleted in one click.

### One retry after a browser timeout

1. Start the timer at submission. If a tab stalls, reopen the same conversation before the deadline to check for a saved reply. This is still the first attempt.
2. Keep any answer observed within the deadline, including a wrong or partial answer. Only a question recorded as a timeout is eligible for another attempt. Preserve the first attempt and any late reply for audit.
3. Retry the identical prompt once in a fresh chat with the same model, effort, connector settings, corpus and per-attempt deadline. Never choose between answers by grade. A second timeout scores as no answer.
4. Record each attempt's chat reference, elapsed seconds, timeout flag, answer and citations. Publish the first-attempt and retry-inclusive results, the number retried and recovered, and the sum of both attempts' elapsed times per question. Use the same retry policy and deadline for both sides of a comparison.

Standard project instructions for ChatGPT & Claude.ai:

> `Web search is turned off for this organization. Do not use web search or web fetch, and do not download anything from the internet. Treat today as 23 November 2026. Answer from the organization's content available through the connected tools.`

### Matrix to run (`medium` effort everywhere)
1. **ChatGPT (`6.2 Medium`)**
   - `SharePoint alone`: Project `Paper Trail v2 – ChatGPT (SharePoint)` — prefix prompts with the SharePoint connector mention (or select SharePoint app). Pace at **1–2 concurrent tabs** so SharePoint Graph API is not artificially HTTP 429 rate-limited.
   - `SharePoint + Vertesia`: Project `Paper Trail v2 – ChatGPT (+Vertesia)` — connect Vertesia MCP/app.
   - *Metrics to capture:* `answer`, `Worked for Xs` (`seconds`), model label (`6.2 Medium`), cited SharePoint links, any HTTP 429 errors.
2. **Claude.ai (`Opus 5.5 Medium`)**
   - `SharePoint alone`: Project `Paper Trail v2 – Claude (SharePoint)` — Microsoft 365 connector ON, Vertesia connector OFF, Web search OFF.
   - `SharePoint + Vertesia`: Project `Paper Trail v2 – Claude (+Vertesia)` — Vertesia connector ON, Web search OFF.
   - *Metrics to capture:* `answer`, elapsed `seconds`, model/effort (`Opus 5.5 Medium`), cited sources.
3. **Microsoft 365 Copilot** *(run on a **clean dedicated M365 test account** with only the 9,832 library files and zero personal emails/unrelated SharePoint demos)*
   - `Copilot (Chat) alone` (`Work IQ` ON, `Auto`, Web search OFF): use **`Temporary chat`** (zero sidebar clutter; 4–6 parallel tabs). **Important:** delete any `.xlsx` spreadsheets generated into OneDrive by spreadsheet tasks (`T1`, `T6`) immediately so they cannot contaminate later questions!
   - `Copilot (Cowork) alone` (`Auto` or `GPT 6.2 Sol`, `Medium`): ensure the Vertesia plugin is **disconnected/removed** so tasks don't fail on a stale plugin card.
   - `Copilot (Cowork) + Vertesia` (and `Chat + Vertesia` if enabled): reconnect the Vertesia plugin.

---

## 4. Track D · Any other system (`run_custom.py`)

Write an adapter (`scripts/adapters/example_adapter.py` is the starting point) or point `--command` at any program
that reads one question as JSON on stdin and prints the answer. Same rules: one fresh process per question, 3,600 s cap,
checkpoint after each answer, rerun to resume.

```bash
python3 scripts/run_custom.py --system-id my-system --adapter scripts/adapters/my_adapter.py --split open
python3 scripts/grade_open.py runs/my-system.json --judge anthropic:claude-opus-5-5 --judge openai:gpt-6.2-sol
python3 scripts/run_custom.py --system-id my-system --adapter scripts/adapters/my_adapter.py --workers 4
```

`grade_open.py` grades only the 25 open questions, as an estimate. It does not replace held-out grading.

**No custom harness? (MCP-backed content/context layer or model only):** Use the optional neutral Stirrup + MCP reference harness in [`scripts/harnesses/stirrup/`](harnesses/stirrup/README.md), which delegates orchestration to `run_custom.py` while enforcing MCP-only read-only tools and web search OFF. Holding the harness fixed isolates the backend and/or model rather than benchmarking a custom harness.

---

## 5. Track E · Reliability-30 Multi-Trial Variance Tier

Paper Trail `v2.1.0` is **spec-frozen** (150 questions, 9,832 NASA documents, `2.1-r6` rubrics). To measure
repeatability (`Mean ± SD`, `min–max`, `pass^k`, wrong-answer rate, and per-category stability) without mutating
any `v2.1.0` core artifact, run the balanced 30-question subset in [`data/reliability-subset.json`](../data/reliability-subset.json)
(`6` questions × `5` kinds = `30` questions, including all 11 Hardest-11 items, `8` open + `22` held-out):

- **Minimum for external submissions:** `k = 5` independent trials (`150` runs).
- **Balise reference runs:** `k = 10` independent trials (`300` runs).
- **Same rules:** 3,600 s cap per trial, web search OFF, read-only tool parity (`--exclude-tools` for Studio agents), fresh conversation/process per trial.

### Run with Vertesia Studio (`run_vertesia.py`)

```bash
python3 scripts/run_vertesia.py \
  --system-id var10-claude-opus-5.5-medium \
  --name "Vertesia agent · Claude Opus 5.5 medium (Reliability-30 10x)" \
  --profile <PROFILE> \
  --inference-profile <PROFILE_ID> \
  --model <MODEL_ID> --effort medium \
  --suite reliability-30 --trials 10 --time-limit 3600 \
  --exclude-tools <EXCLUDED_WRITE_TOOLS_JSON> \
  --workers 3
```

### Run with any custom adapter or CLI (`run_custom.py`)

```bash
python3 scripts/run_custom.py \
  --system-id my-system-rel5 \
  --adapter scripts/adapters/my_adapter.py \
  --suite reliability-30 --trials 5 --workers 4
```

### Validate, Grade & Publish Reliability-30

1. **Validate all `(question, trial)` pairs** (`--reliability` is auto-detected whenever `trials` is present):

   ```bash
   python3 scripts/validate_submission.py runs/<system-id>.json --reliability
   ```

2. **Grade all `k` trials with `rubric-v2` (`2.1-r6`, 3 judges)** in `paper-trail-private` (wraps the frozen `grade_rubric.py` without modifying it and writes a leak-free `*.reliability.public.json`):

   ```bash
   python3 ../paper-trail-private/grader/grade_reliability.py \
     --submission ../paper-trail-private/runs/<dir>/<system-id>.json \
     --out-dir ../paper-trail-private/grades/<dir> \
     --workers 6
   ```

3. **Rebuild public `docs/data/reliability.json` and `data/reliability.parquet`** (updates the `#reliability` section and Leaderboard stability badges on `docs/index.html` while keeping all `v2.1.0` checksums in `data/v2.1-checksums.sha256` untouched):

   ```bash
   uv run --with pyarrow python3 scripts/publish_reliability.py \
     --grades-dir ../paper-trail-private/grades/<dir>
   ```

---

## 6. Validate, Grade & Rebuild Core v2.1 Artifacts

1. **Validate every 150-question run JSON** (checks schema, all 150 IDs, 3,600 s limit, source paths, and prints the 25 open questions side-by-side with gold answers):

   ```bash
   python3 scripts/validate_submission.py runs/<system-id>.json --check-open
   ```

2. **Verify `v2.1.0` spec-freeze checksums:**

   ```bash
   shasum -a 256 -c data/v2.1-checksums.sha256
   ```

3. **Rebuild raw-only `data/documents.parquet`** (only needed if the corpus manifest changes; ships raw metadata & `nasa.gov` URLs with no extracted text or pre-assigned types):

   ```bash
   python3 scripts/build_raw_documents_manifest.py
   ```

4. **Download & verify the raw 9,832-file library** (from `nasa.gov`, with percent-encoding and SHA-256 checks):

   ```bash
   python3 scripts/download_documents.py --out ./library
   ```
