# Mastra + MCP Reference Harness for Paper Trail v2.1

Our fastest, leanest reference harness for evaluating any **MCP-backed content / context layer** (or **model**) on Paper Trail v2.1, built on [`@mastra/core`](https://mastra.ai/), `@mastra/mcp`, and the Vercel AI SDK.

**Why choose Mastra:**
- **Fast & low token burn:** 33–38 s median latency and 205K input tokens/q on our published Vertesia baseline.
- **First-class native prompt caching:** Native `cacheControl` for Anthropic (78–91% cached input tokens across our 3 published Mastra rows) plus exact `cached_input_tokens`, `reasoning_tokens`, `llm_calls`, and `tool_calls` telemetry.
- **Direct leaderboard anchors:** Compare directly against our 3 published Mastra rows (`46.3` Pinecone RAG, `65.0` Mastra Workspace + Pinecone, `93.0` Mastra + Vertesia).
- **Delegates orchestration to `scripts/run_custom.py`:** Fresh process per question, 3,600 s hard timeout, atomic checkpointing/resume, and Reliability-30 multi-trial support.

*(Prefer Python or want Stirrup's built-in `code_exec` + `view_image` scratchpad? See [`scripts/harnesses/stirrup/`](../stirrup/README.md).)*

**What this measures:** Holding the harness fixed on Mastra isolates the content/context layer and/or model — it does **not** benchmark a custom agent harness. Teams benchmarking their own agent harness should plug directly into [`scripts/run_custom.py`](../../run_custom.py).

## Quick Start

Requires Node.js 20+, `pnpm`, and Python 3 (for `scripts/run_custom.py`).

### 1. Install and create local configs

```bash
cd scripts/harnesses/mastra
pnpm install
cp mcp.example.json mcp.json
cp system.example.json system.json
```

Edit `mcp.json` (both `mcp.json` and `system.json` are gitignored). Standard MCP transports are supported:
- **Streamable HTTP / SSE:** `{"url": "https://...", "headers": {"Authorization": "Bearer ${API_KEY}"}}`
- **Stdio:** `{"command": "npx", "args": ["-y", "my-mcp-server"], "env": {"API_KEY": "${API_KEY}"}}`

### 2. Verify exposed MCP tools (read-only check)

```bash
npx tsx scripts/harnesses/mastra/mastra_mcp.ts list-tools \
  --mcp-config scripts/harnesses/mastra/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*"
```

On full-featured enterprise MCP servers, prefer `--allow-tools "search_*,fetch_*,list_content_types,..."` to explicitly expose only read-only content/context tools (blocking write tools and any admin or past-run/conversation history tools).

### 3. Qualify on the 25 open questions

Set your provider API key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY`, or `gcloud` ADC with `VERTEXAI_PROJECT` / `VERTEXAI_LOCATION`):

```bash
npx tsx scripts/harnesses/mastra/mastra_mcp.ts run \
  --system-id my-backend-mastra-opus-medium \
  --system scripts/harnesses/mastra/system.json \
  --mcp-config scripts/harnesses/mastra/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*" \
  --model anthropic/claude-opus-5-5 --effort medium \
  --split open --workers 4

python3 scripts/grade_open.py runs/my-backend-mastra-opus-medium.json --judge anthropic:claude-opus-5-5
```

### 4. Run all 150 questions and validate

Drop `--split open` (resumes automatically from the 25 completed):

```bash
npx tsx scripts/harnesses/mastra/mastra_mcp.ts run \
  --system-id my-backend-mastra-opus-medium \
  --system scripts/harnesses/mastra/system.json \
  --mcp-config scripts/harnesses/mastra/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*" \
  --model anthropic/claude-opus-5-5 --effort medium \
  --workers 4

python3 scripts/validate_submission.py runs/my-backend-mastra-opus-medium.json
```

## Options

- **Models (`--model`):** `anthropic/claude-opus-5-5`, `openai/gpt-6.2-sol`, `google/gemini-4-neon`, `vertex/gemini-helium` (with `VERTEXAI_PROJECT` + `VERTEXAI_LOCATION=global`).
- **Read-only local workspace (`--library-dir`):** Mounts a local directory read-only via Mastra `LocalFilesystem` (write/edit/delete/mkdir disabled).
- **OAuth 2.0 auto-refresh:** Pass `--oauth-token-file`, `--oauth-token-env`, and `--oauth-token-url` for long runs against OAuth-protected MCP servers.
- **Reliability-30:** Add `--suite reliability-30 --trials 5`.
