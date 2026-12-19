#!/usr/bin/env tsx
/**
 * First-class Mastra + MCP reference harness for Paper Trail v2.1.
 *
 * Fast, low-token TypeScript reference harness built on `@mastra/core`, `@mastra/mcp`,
 * and the Vercel AI SDK (`@ai-sdk/anthropic`, `@ai-sdk/openai`, `@ai-sdk/google`,
 * `@ai-sdk/google-vertex`) with native prompt caching and exact `cached_input_tokens`
 * telemetry. Delegates batch orchestration, fresh-process isolation, 3,600 s timeouts,
 * checkpointing, and Reliability-30 trials to `scripts/run_custom.py`.
 *
 * Subcommands:
 *   list-tools   Connect to mcp.json and print exposed/blocked MCP tools.
 *   worker       Single-question stdin/stdout worker for `scripts/run_custom.py --command`.
 *   run          Run open, held-out, full 150, or reliability-30 via `scripts/run_custom.py`.
 */
import fs from "fs";
import os from "os";
import path from "path";
import { spawnSync } from "child_process";
import { fileURLToPath } from "url";
import dotenv from "dotenv";
import { Agent } from "@mastra/core/agent";
import { Workspace, LocalFilesystem, WORKSPACE_TOOLS } from "@mastra/core/workspace";
import { MCPClient } from "@mastra/mcp";
import { anthropic } from "@ai-sdk/anthropic";
import { openai } from "@ai-sdk/openai";
import { google } from "@ai-sdk/google";
import { createVertex } from "@ai-sdk/google-vertex";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, "../../..");
const RUN_CUSTOM = path.join(ROOT, "scripts/run_custom.py");
const DEFAULT_DOCUMENTS = path.join(ROOT, "docs/data/documents.json");
const REFERENCE_DATE = "23 November 2026";

dotenv.config({ path: path.join(ROOT, ".env"), quiet: true });

const ENV_VAR_RE = /\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}/g;
const S3_URI_RE = /^s3:\/\/[^/]+\//;

function expandEnvVars(obj: any): any {
  if (typeof obj === "string") {
    return obj.replace(ENV_VAR_RE, (_m, varName: string, fallback?: string) => {
      if (process.env[varName] !== undefined) return process.env[varName]!;
      if (fallback !== undefined) return fallback;
      throw new Error(`Environment variable '${varName}' referenced in MCP config is not set.`);
    });
  }
  if (Array.isArray(obj)) return obj.map(expandEnvVars);
  if (obj && typeof obj === "object") {
    const out: Record<string, any> = {};
    for (const [k, v] of Object.entries(obj)) out[k] = expandEnvVars(v);
    return out;
  }
  return obj;
}

function globToRegex(pat: string): RegExp {
  const escaped = pat.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".");
  return new RegExp(`^${escaped}$`, "i");
}

function parseCsv(raw?: string): string[] {
  if (!raw) return [];
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function matchesPatterns(serverName: string, toolName: string, patterns: string[]): boolean {
  const candidates = [toolName, `${serverName}_${toolName}`, `${serverName}__${toolName}`];
  return patterns.some((pat) => {
    const rx = globToRegex(pat);
    return candidates.some((c) => rx.test(c));
  });
}

async function refreshOAuthTokenIfNeeded(
  tokenFile: string,
  envVar: string,
  tokenUrl?: string,
  skewSeconds = 300,
): Promise<void> {
  const tok = JSON.parse(fs.readFileSync(tokenFile, "utf-8"));
  const obtained = Number(tok.obtained_at || 0);
  const expiresIn = Number(tok.expires_in || 3600);
  const now = Math.floor(Date.now() / 1000);
  const url = tokenUrl || tok.token_url;
  const needsRefresh = now - obtained >= Math.max(60, expiresIn - skewSeconds);

  if (needsRefresh && tok.refresh_token && tok.client_id && url) {
    const body = new URLSearchParams({
      grant_type: "refresh_token",
      refresh_token: tok.refresh_token,
      client_id: tok.client_id,
    });
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
    });
    if (!resp.ok) {
      throw new Error(`OAuth token refresh failed: HTTP ${resp.status} ${await resp.text()}`);
    }
    const nt: any = await resp.json();
    nt.client_id = tok.client_id;
    nt.token_url = url;
    if (!nt.refresh_token) nt.refresh_token = tok.refresh_token;
    nt.obtained_at = Math.floor(Date.now() / 1000);
    const tmp = `${tokenFile}.tmp.${process.pid}`;
    fs.writeFileSync(tmp, JSON.stringify(nt, null, 2), { mode: 0o600 });
    fs.renameSync(tmp, tokenFile);
    process.env[envVar] = String(nt.access_token);
    return;
  }
  if (!tok.access_token) {
    throw new Error(`No access_token found in ${tokenFile}`);
  }
  process.env[envVar] = String(tok.access_token);
}

function buildMcpClient(mcpConfigPath: string, serverFilter: string[]): MCPClient {
  const raw = expandEnvVars(JSON.parse(fs.readFileSync(mcpConfigPath, "utf-8")));
  const mcpServers = raw.mcpServers || raw.servers || {};
  const servers: Record<string, any> = {};

  for (const [name, cfg] of Object.entries<any>(mcpServers)) {
    if (serverFilter.length > 0 && !serverFilter.includes(name)) continue;
    if (cfg.url) {
      servers[name] = {
        url: new URL(cfg.url),
        ...(cfg.headers ? { requestInit: { headers: cfg.headers } } : {}),
      };
    } else if (cfg.command) {
      servers[name] = {
        command: cfg.command,
        args: cfg.args || [],
        ...(cfg.env ? { env: cfg.env } : {}),
      };
    } else {
      throw new Error(`MCP server '${name}' must define either 'url' or 'command'.`);
    }
  }
  if (Object.keys(servers).length === 0) {
    throw new Error(`No MCP servers selected from ${mcpConfigPath}`);
  }
  return new MCPClient({ id: "paper-trail-mastra", servers, timeout: 120_000 });
}

async function discoverFilteredTools(
  mcp: MCPClient,
  allowPatterns: string[],
  disallowPatterns: string[],
): Promise<{ tools: Record<string, any>; exposed: string[]; blocked: string[] }> {
  const toolsets = await mcp.listToolsets();
  const tools: Record<string, any> = {};
  const exposed: string[] = [];
  const blocked: string[] = [];

  for (const [serverName, serverTools] of Object.entries<Record<string, any>>(toolsets)) {
    for (const [toolName, toolObj] of Object.entries<any>(serverTools)) {
      const qualified = `${serverName}_${toolName}`;
      if (allowPatterns.length > 0 && !matchesPatterns(serverName, toolName, allowPatterns)) {
        blocked.push(qualified);
        continue;
      }
      if (disallowPatterns.length > 0 && matchesPatterns(serverName, toolName, disallowPatterns)) {
        blocked.push(qualified);
        continue;
      }
      tools[qualified] = toolObj;
      exposed.push(qualified);
    }
  }
  if (exposed.length === 0) {
    throw new Error(`No MCP tools remained after filtering (blocked=${blocked.length}).`);
  }
  return { tools, exposed, blocked };
}

function resolveModel(
  modelSpec: string,
  effort: string,
  promptCache: boolean,
): { model: any; providerOptions?: Record<string, any> } {
  let provider = "";
  let modelId = modelSpec;
  if (modelSpec.includes("/")) {
    const idx = modelSpec.indexOf("/");
    provider = modelSpec.slice(0, idx).toLowerCase();
    modelId = modelSpec.slice(idx + 1);
  } else if (modelSpec.startsWith("claude")) {
    provider = "anthropic";
  } else if (modelSpec.startsWith("gpt-") || modelSpec.startsWith("o1") || modelSpec.startsWith("o3") || modelSpec.startsWith("o4")) {
    provider = "openai";
  } else if (modelSpec.startsWith("gemini")) {
    provider = "google";
  } else {
    throw new Error(`Specify provider prefix in --model (e.g. anthropic/..., openai/..., google/..., vertex/...): got '${modelSpec}'`);
  }

  const hasEffort = effort && effort.toLowerCase() !== "none";
  if (provider === "anthropic") {
    const opts: Record<string, any> = { thinking: { type: "adaptive" } };
    if (hasEffort) opts.effort = effort;
    if (promptCache) opts.cacheControl = { type: "ephemeral" };
    return { model: anthropic(modelId), providerOptions: { anthropic: opts } };
  }
  if (provider === "openai") {
    const opts: Record<string, any> = {};
    if (hasEffort) opts.reasoningEffort = effort;
    return { model: openai(modelId), providerOptions: hasEffort ? { openai: opts } : undefined };
  }
  if (provider === "google") {
    return { model: google(modelId), providerOptions: undefined };
  }
  if (provider === "vertex" || provider === "vertex_ai") {
    const vertex = createVertex({
      project: process.env.VERTEXAI_PROJECT || process.env.GOOGLE_CLOUD_PROJECT,
      location: process.env.VERTEXAI_LOCATION || process.env.GOOGLE_CLOUD_LOCATION || "global",
    });
    return { model: vertex(modelId), providerOptions: undefined };
  }
  throw new Error(`Unsupported provider '${provider}' in --model '${modelSpec}'. Use anthropic/, openai/, google/, or vertex/.`);
}

function buildInstructions(hasMcp: boolean, hasWorkspace: boolean, extra?: string): string {
  const sourceDesc =
    hasMcp && hasWorkspace
      ? "a 9,832-document NASA library accessed via the connected read-only MCP tools and read-only workspace filesystem tools"
      : hasWorkspace
        ? "a 9,832-document NASA library mounted read-only in your Mastra Workspace filesystem"
        : "a 9,832-document NASA library accessed exclusively through the connected read-only MCP tools";

  let text =
    `Treat today as ${REFERENCE_DATE}. ` +
    `You are answering an enterprise document benchmark question strictly from ${sourceDesc}.\n` +
    `Rules:\n` +
    `1. Answer ONLY from evidence retrieved from the library. Do NOT use outside knowledge, general memory, or web search.\n` +
    `2. Search thoroughly — issue multiple targeted queries, reads, or aggregations when counting, listing, reconciling across folders, or verifying clauses, numbers, and dates.\n` +
    `3. Cite the exact relative library paths of the documents you relied on (e.g., \`Agreements/Active/HQ/...pdf\`).\n` +
    `4. If after thorough searching the answer cannot be found in the library, clearly state that rather than guessing.`;
  if (extra && extra.trim()) {
    text += `\n\nAdditional backend guidance:\n${extra.trim()}`;
  }
  return text;
}

function loadValidPaths(): Set<string> {
  if (!fs.existsSync(DEFAULT_DOCUMENTS)) return new Set();
  const docs = JSON.parse(fs.readFileSync(DEFAULT_DOCUMENTS, "utf-8"));
  return new Set(docs.map((d: any) => d.path).filter((p: any) => typeof p === "string"));
}

function extractSourcesFromText(answer: string, toolTexts: string[], validPaths: Set<string>): string[] {
  if (validPaths.size === 0) return [];
  const combined = `${answer}\n${toolTexts.join("\n")}`;
  const found: Array<[number, string]> = [];
  for (const p of validPaths) {
    const idx = combined.indexOf(p);
    if (idx !== -1) found.push([idx, p]);
  }
  found.sort((a, b) => a[0] - b[0]);
  return found.map(([, p]) => p);
}

function parseFlags(argv: string[]) {
  const subcommand = argv[0];
  const opts: Record<string, string | boolean> = {};
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--no-prompt-cache") {
      opts["prompt-cache"] = false;
    } else if (a === "--prompt-cache" || a === "--verbose" || a === "-h" || a === "--help") {
      opts[a.replace(/^-+/, "")] = true;
    } else if (a.startsWith("--")) {
      const k = a.slice(2);
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith("--")) {
        opts[k] = next;
        i++;
      } else {
        opts[k] = true;
      }
    }
  }
  return { subcommand, opts };
}

function printHelp() {
  console.log(`Usage: tsx mastra_mcp.ts <list-tools|worker|run> [options]

Subcommands:
  list-tools   Connect to --mcp-config and print exposed/blocked MCP tools
  worker       Single-question stdin/stdout worker for scripts/run_custom.py
  run          Run Paper Trail questions via scripts/run_custom.py

Common options:
  --mcp-config <path>          Path to mcp.json (supports \${ENV_VAR} expansion)
  --library-dir <path>         Optional read-only local directory mounted in Mastra Workspace
  --servers <a,b>              Comma-separated server names from mcp.json (default: all)
  --allow-tools <globs>        Comma-separated glob allowlist (matches tool or server_tool)
  --disallow-tools <globs>     Comma-separated glob denylist
  --model <provider/id>        Model (e.g. anthropic/claude-opus-5-5, openai/gpt-6.2-sol,
                               google/gemini-4-neon, vertex/gemini-helium)
  --effort <level>             Reasoning effort: low, medium, high, or none (default: medium)
  --max-steps <n>              Max agent steps per question (default: 40)
  --prompt-cache / --no-prompt-cache   Enable Anthropic prompt caching (default: on)
  --oauth-token-file <path>    Optional OAuth 2.0 JSON token file with auto-refresh
  --oauth-token-env <name>     Env var name to set from --oauth-token-file
  --oauth-token-url <url>      Optional OAuth token endpoint URL
  --extra-instructions <text>  Optional read-only backend guidance

Run-only options (forwarded to scripts/run_custom.py):
  --system-id <id>             Output stem: <out-dir>/<system-id>.json
  --system <path>              Path to system metadata JSON (see system.example.json)
  --split <open|held-out>      Run one split only
  --ids <M1,P2,...>            Comma-separated question IDs
  --suite <reliability-30>     Run frozen Reliability-30 subset
  --trials <n>                 Independent trials per question (default: 1)
  --workers <n>                Parallel questions (default: 4)
  --time-limit <sec>           Per-question timeout in seconds (default: 3600)
  --out-dir <path>             Output directory (default: ./runs)`);
}

function installedMastraVersion(): string {
  try {
    const corePkg = JSON.parse(
      fs.readFileSync(path.join(__dirname, "node_modules/@mastra/core/package.json"), "utf-8"),
    );
    const mcpPkg = JSON.parse(
      fs.readFileSync(path.join(__dirname, "node_modules/@mastra/mcp/package.json"), "utf-8"),
    );
    return `@mastra/core@${corePkg.version}, @mastra/mcp@${mcpPkg.version}`;
  } catch {
    return "@mastra/core, @mastra/mcp";
  }
}

async function cmdListTools(opts: Record<string, string | boolean>) {
  const mcpConfig = String(opts["mcp-config"] || "");
  if (!mcpConfig) throw new Error("--mcp-config is required for list-tools");
  if (opts["oauth-token-file"] && opts["oauth-token-env"]) {
    await refreshOAuthTokenIfNeeded(
      path.resolve(String(opts["oauth-token-file"])),
      String(opts["oauth-token-env"]),
      opts["oauth-token-url"] ? String(opts["oauth-token-url"]) : undefined,
    );
  }
  const mcp = buildMcpClient(path.resolve(mcpConfig), parseCsv(opts.servers as string));
  try {
    const { exposed, blocked } = await discoverFilteredTools(
      mcp,
      parseCsv(opts["allow-tools"] as string),
      parseCsv(opts["disallow-tools"] as string),
    );
    console.log(`Exposed MCP tools (${exposed.length}):`);
    for (const t of exposed) console.log(`  + ${t}`);
    if (blocked.length > 0) {
      console.log(`Blocked MCP tools (${blocked.length}):`);
      for (const t of blocked) console.log(`  - ${t}`);
    }
  } finally {
    await mcp.disconnect();
  }
}

async function cmdWorker(opts: Record<string, string | boolean>) {
  // Keep any library logs strictly off stdout (run_custom.py parses stdout as JSON).
  const realWrite = process.stdout.write.bind(process.stdout);
  console.log = (...args: any[]) => console.error(...args);

  const mcpConfig = opts["mcp-config"] ? path.resolve(String(opts["mcp-config"])) : null;
  const libraryDir = opts["library-dir"] ? path.resolve(String(opts["library-dir"])) : null;
  if (!mcpConfig && !libraryDir) throw new Error("Provide --mcp-config and/or --library-dir.");

  const modelSpec = String(opts.model || "");
  if (!modelSpec) throw new Error("--model is required.");

  if (opts["oauth-token-file"]) {
    if (!opts["oauth-token-env"]) throw new Error("--oauth-token-env is required with --oauth-token-file.");
    await refreshOAuthTokenIfNeeded(
      path.resolve(String(opts["oauth-token-file"])),
      String(opts["oauth-token-env"]),
      opts["oauth-token-url"] ? String(opts["oauth-token-url"]) : undefined,
    );
  }

  const stdinText = fs.readFileSync(0, "utf-8");
  const question = JSON.parse(stdinText);
  const effort = String(opts.effort || "medium");
  const maxSteps = Number(opts["max-steps"] || 40);
  const promptCache = opts["prompt-cache"] !== false;

  const { model, providerOptions } = resolveModel(modelSpec, effort, promptCache);
  let mcp: MCPClient | null = null;
  let tools: Record<string, any> = {};

  try {
    if (mcpConfig) {
      mcp = buildMcpClient(mcpConfig, parseCsv(opts.servers as string));
      const discovered = await discoverFilteredTools(
        mcp,
        parseCsv(opts["allow-tools"] as string),
        parseCsv(opts["disallow-tools"] as string),
      );
      tools = discovered.tools;
    }

    let workspace: Workspace | undefined;
    if (libraryDir) {
      workspace = new Workspace({
        id: "paper-trail-mastra-workspace",
        name: "Paper Trail Read-Only Library",
        filesystem: new LocalFilesystem({ basePath: libraryDir, readOnly: true }),
        tools: {
          [WORKSPACE_TOOLS.FILESYSTEM.WRITE_FILE]: { enabled: false },
          [WORKSPACE_TOOLS.FILESYSTEM.EDIT_FILE]: { enabled: false },
          [WORKSPACE_TOOLS.FILESYSTEM.DELETE]: { enabled: false },
          [WORKSPACE_TOOLS.FILESYSTEM.MKDIR]: { enabled: false },
        },
      });
    }

    const agent = new Agent({
      id: "paper-trail-mastra-mcp",
      name: "Paper Trail Mastra Agent",
      instructions: buildInstructions(
        Boolean(mcpConfig),
        Boolean(libraryDir),
        opts["extra-instructions"] ? String(opts["extra-instructions"]) : undefined,
      ),
      model,
      tools,
      ...(workspace ? { workspace } : {}),
    });

    const prompt = question.prompt || `Treat today as ${REFERENCE_DATE}. ${question.question}`;
    const res = await agent.generate(prompt, {
      maxSteps,
      ...(providerOptions ? { providerOptions } : {}),
    });

    const steps = (res as any).steps || [];
    let toolCalls = 0;
    const toolTexts: string[] = [];
    for (const s of steps) {
      if (Array.isArray(s.toolCalls)) toolCalls += s.toolCalls.length;
      if (Array.isArray(s.toolResults)) {
        for (const tr of s.toolResults) {
          toolTexts.push(typeof tr === "string" ? tr : JSON.stringify(tr).slice(0, 8000));
        }
      }
    }

    const totalUsage: any = (res as any).totalUsage || res.usage || {};
    const inputTokens = typeof totalUsage.inputTokens === "number" ? totalUsage.inputTokens : null;
    const cachedInputTokens = typeof totalUsage.cachedInputTokens === "number" ? totalUsage.cachedInputTokens : 0;
    const outputTokens = typeof totalUsage.outputTokens === "number" ? totalUsage.outputTokens : null;
    const reasoningTokens = typeof totalUsage.reasoningTokens === "number" ? totalUsage.reasoningTokens : null;

    let answer = (res.text || "").trim();
    let extraSteps = 0;
    let extraIn = 0;
    let extraCached = 0;
    let extraOut = 0;

    if (!answer && steps.length > 0) {
      const synth = await agent.generate(
        [
          { role: "user", content: prompt },
          {
            role: "user",
            content:
              "You reached the step limit. Synthesize your final answer now from the evidence already retrieved (do not call more tools).",
          },
        ],
        { maxSteps: 1, ...(providerOptions ? { providerOptions } : {}) },
      );
      answer = (synth.text || "").trim();
      const su: any = (synth as any).totalUsage || synth.usage || {};
      extraSteps = 1;
      extraIn = typeof su.inputTokens === "number" ? su.inputTokens : 0;
      extraCached = typeof su.cachedInputTokens === "number" ? su.cachedInputTokens : 0;
      extraOut = typeof su.outputTokens === "number" ? su.outputTokens : 0;
    }

    const validPaths = loadValidPaths();
    const sources = extractSourcesFromText(answer, toolTexts, validPaths);

    const payload: Record<string, any> = {
      answer,
      sources,
      input_tokens: inputTokens !== null ? inputTokens + extraIn : null,
      cached_input_tokens: cachedInputTokens + extraCached,
      output_tokens: outputTokens !== null ? outputTokens + extraOut : null,
      llm_calls: (steps.length || 1) + extraSteps,
      tool_calls: toolCalls,
    };
    if (reasoningTokens !== null) payload.reasoning_tokens = reasoningTokens;

    realWrite(`${JSON.stringify(payload)}\n`);
  } finally {
    if (mcp) await mcp.disconnect().catch(() => {});
  }
}

function shlexQuote(arg: string): string {
  return `'${arg.replace(/'/g, "'\"'\"'")}'`;
}

function cmdRun(opts: Record<string, string | boolean>) {
  const systemId = String(opts["system-id"] || "");
  if (!systemId) throw new Error("--system-id is required.");
  if (!opts["mcp-config"] && !opts["library-dir"]) {
    throw new Error("Provide --mcp-config and/or --library-dir.");
  }
  const modelSpec = String(opts.model || "");
  if (!modelSpec) throw new Error("--model is required.");

  const tsxBin = path.join(__dirname, "node_modules/.bin/tsx");
  const workerArgs = [
    tsxBin,
    __filename,
    "worker",
    "--model",
    modelSpec,
    "--effort",
    String(opts.effort || "medium"),
    "--max-steps",
    String(opts["max-steps"] || 40),
    opts["prompt-cache"] === false ? "--no-prompt-cache" : "--prompt-cache",
  ];
  if (opts["mcp-config"]) workerArgs.push("--mcp-config", path.resolve(String(opts["mcp-config"])));
  if (opts["library-dir"]) workerArgs.push("--library-dir", path.resolve(String(opts["library-dir"])));
  for (const k of [
    "servers",
    "allow-tools",
    "disallow-tools",
    "oauth-token-env",
    "oauth-token-url",
    "extra-instructions",
  ]) {
    if (opts[k]) workerArgs.push(`--${k}`, String(opts[k]));
  }
  if (opts["oauth-token-file"]) {
    workerArgs.push("--oauth-token-file", path.resolve(String(opts["oauth-token-file"])));
  }

  const systemMeta: Record<string, any> = opts.system
    ? JSON.parse(fs.readFileSync(path.resolve(String(opts.system)), "utf-8"))
    : {};
  systemMeta.harness = systemMeta.harness || "Mastra";
  systemMeta.harness_version = systemMeta.harness_version || installedMastraVersion();
  if (!systemMeta.model || String(systemMeta.model).startsWith("Exact model")) {
    systemMeta.model = modelSpec;
  }
  const effortStr = String(opts.effort || "medium");
  if (!systemMeta.reasoning_effort || String(systemMeta.reasoning_effort).startsWith("Effort")) {
    systemMeta.reasoning_effort = effortStr.toLowerCase() === "none" ? "" : effortStr;
  }

  const tmpSys = path.join(os.tmpdir(), `pt-mastra-sys-${process.pid}.json`);
  fs.writeFileSync(tmpSys, JSON.stringify(systemMeta, null, 2), "utf-8");

  try {
    const runnerArgs = [
      RUN_CUSTOM,
      "--system-id",
      systemId,
      "--command",
      workerArgs.map(shlexQuote).join(" "),
      "--system",
      tmpSys,
      "--workers",
      String(opts.workers || 4),
      "--time-limit",
      String(opts["time-limit"] || 3600),
      "--trials",
      String(opts.trials || 1),
    ];
    if (opts.split) runnerArgs.push("--split", String(opts.split));
    if (opts.ids) runnerArgs.push("--ids", String(opts.ids));
    if (opts.suite) runnerArgs.push("--suite", String(opts.suite));
    if (opts["out-dir"]) runnerArgs.push("--out-dir", String(opts["out-dir"]));

    const proc = spawnSync("python3", runnerArgs, { stdio: "inherit" });
    process.exit(proc.status ?? 1);
  } finally {
    if (fs.existsSync(tmpSys)) fs.unlinkSync(tmpSys);
  }
}

async function main() {
  const { subcommand, opts } = parseFlags(process.argv.slice(2));
  if (!subcommand || opts.h || opts.help) {
    printHelp();
    return;
  }
  if (subcommand === "list-tools") {
    await cmdListTools(opts);
  } else if (subcommand === "worker") {
    await cmdWorker(opts);
  } else if (subcommand === "run") {
    cmdRun(opts);
  } else {
    throw new Error(`Unknown subcommand '${subcommand}'. Use list-tools, worker, or run.`);
  }
}

main().catch((err) => {
  console.error(err instanceof Error ? err.stack || err.message : String(err));
  process.exit(1);
});
