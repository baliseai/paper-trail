# Stirrup + MCP Reference Harness for Paper Trail v2.1

An optional, neutral Python reference harness built on [Stirrup](https://github.com/ArtificialAnalysis/Stirrup) (Artificial Analysis's open-source agent framework) and MCP.

**When to use this:** You want to evaluate your **content/context layer** (via any read-only MCP server) or a **language model** on Paper Trail without writing an agent loop, step caps, context compaction, or token tracking from scratch.

**What this measures:** Holding the harness fixed on Stirrup isolates the content/context layer and/or model — it does **not** benchmark a custom agent harness. If you are benchmarking your own agent/harness, plug directly into [`scripts/run_custom.py`](../../run_custom.py).

## Benchmark Rules Enforced Automatically

- **Read-only MCP + local scratchpad:** Stirrup's default web search and browsing tools are disabled. By default, `--code-exec` gives the agent a fresh isolated temporary scratchpad (`LocalCodeExecToolProvider`) for Python math, sorting, counting, and table reconciliation (no network access); pass `--no-code-exec` for strictly MCP-only runs, or `--library-dir ./library` for raw-file baselines.
- **Reference date:** `Treat today as 23 November 2026.`
- **Isolation & limits:** Delegates orchestration to `scripts/run_custom.py` — fresh process per question, 3,600 s hard timeout (`SIGKILL` on process group), atomic checkpointing/resume, and Reliability-30 multi-trial support.
- **Read-only enforcement:** Use `--allow-tools` or `--disallow-tools` (glob patterns matching `server__tool` or `tool`) to restrict tools. On full-featured enterprise MCP servers, prefer `--allow-tools` to explicitly expose only read-only document/context tools (excluding write tools and any admin or past-run/conversation history tools).
- **Permissive real-world MCP schemas:** Handles untyped JSON Schema fields (`allow_undefined_type=True`) and strips `None` optional parameters automatically.
- **Secrets stay out of JSON:** `${ENV_VAR}` and `${ENV_VAR:-default}` placeholders inside `mcp.json` are expanded from environment variables (and repo-root `.env` if present).

## Quick Start

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/) (or a virtualenv with `pip install -r` / `pyproject.toml`).

### 1. Configure your MCP server and system metadata

```bash
cp scripts/harnesses/stirrup/mcp.example.json scripts/harnesses/stirrup/mcp.json
cp scripts/harnesses/stirrup/system.example.json scripts/harnesses/stirrup/system.json
```

Edit `mcp.json` (both `mcp.json` and `system.json` in this directory are gitignored). Standard MCP transports are supported:
- **Streamable HTTP / SSE:** `{"url": "https://...", "headers": {"Authorization": "Bearer ${API_KEY}"}}`
- **Stdio:** `{"command": "npx", "args": ["-y", "my-mcp-server"], "env": {"API_KEY": "${API_KEY}"}}`

### 2. Verify exposed MCP tools (read-only check)

```bash
uv run --project scripts/harnesses/stirrup \
  python scripts/harnesses/stirrup/stirrup_mcp.py list-tools \
  --mcp-config scripts/harnesses/stirrup/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*"
```

### 3. Qualify on the 25 open questions

Set your model provider API key (e.g. `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `OPENROUTER_API_KEY`), then run:

```bash
uv run --project scripts/harnesses/stirrup \
  python scripts/harnesses/stirrup/stirrup_mcp.py run \
  --system-id my-backend-stirrup-opus-medium \
  --system scripts/harnesses/stirrup/system.json \
  --mcp-config scripts/harnesses/stirrup/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*" \
  --model anthropic/claude-opus-5-5 \
  --effort medium \
  --split open --workers 4
```

Grade the 25 open answers locally:

```bash
python3 scripts/grade_open.py runs/my-backend-stirrup-opus-medium.json --judge anthropic:claude-opus-5-5
```

### 4. Run all 150 questions and validate

Drop `--split open` (resumes automatically from the 25 already completed):

```bash
uv run --project scripts/harnesses/stirrup \
  python scripts/harnesses/stirrup/stirrup_mcp.py run \
  --system-id my-backend-stirrup-opus-medium \
  --system scripts/harnesses/stirrup/system.json \
  --mcp-config scripts/harnesses/stirrup/mcp.json \
  --disallow-tools "*write*,*create*,*update*,*delete*,*ingest*" \
  --model anthropic/claude-opus-5-5 \
  --effort medium \
  --workers 4

python3 scripts/validate_submission.py runs/my-backend-stirrup-opus-medium.json
```

For the optional Reliability-30 tier, add `--suite reliability-30 --trials 5`.

## Provider Options

- **LiteLLM (default, `--client litellm`):** Any LiteLLM model slug (`anthropic/claude-opus-5-5`, `openai/gpt-6.2-sol`, `vertex_ai/gemini-helium` with `gcloud` ADC + `VERTEXAI_PROJECT`/`VERTEXAI_LOCATION`, `gemini/gemini-4-neon`, `openrouter/...`, `bedrock/...`).
- **OpenAI-compatible endpoint (`--client chat-completions` or `--client open-responses`):** Pass `--base-url https://... --api-key-env MY_API_KEY --model <model-id>`.
- **Local scratchpad & raw-library mode:** `--code-exec` is on by default (fresh temp dir per question, no network); pass `--no-code-exec` for strictly MCP-only, or `--library-dir ./library` (with or without `--mcp-config`) for raw-file baselines.
- **Context window & compaction:** Stirrup automatically summarizes conversation history at `--summarization-cutoff` (default `0.7`) of `--context-window` (default `200000`). Raise `--context-window 1000000` for 1M-context models.
