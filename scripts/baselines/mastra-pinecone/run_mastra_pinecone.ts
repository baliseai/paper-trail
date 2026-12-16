#!/usr/bin/env tsx
/**
 * Paper Trail v2.1 External Baselines: Mastra + Pinecone (Option A: Vector RAG, Option B: Workspace + Pinecone).
 *
 * Option A (`--mode rag`):
 *   Mastra Agent (`@mastra/core/agent`) + `@mastra/rag` `createVectorQueryTool` over Pinecone Serverless
 *   (`papertrailv21`, `text-embedding-3-small`, recursive 1800/200 chunks, raw path metadata only).
 *
 * Option B (`--mode workspace`):
 *   Mastra Workspace (`@mastra/core/workspace`) with read-only `LocalFilesystem` over the exact 9,832
 *   extracted text files (`mastra_workspace_list_files`, `mastra_workspace_read_file`,
 *   `mastra_workspace_file_stat`, `mastra_workspace_grep`) + Pinecone Serverless vector search
 *   (`mastra_workspace_search` over `papertrailv21`). Zero write tools; zero manual categorization.
 *
 * Both run Claude Opus 5.5 (`claude-opus-5-5`, medium effort, adaptive thinking, prompt caching enabled),
 * enforce the 3,600 s hard timeout, track exact token/step/tool telemetry, and checkpoint after every answer.
 *
 * Usage:
 *   npx tsx run_mastra_pinecone.ts --mode rag --split open --workers 4
 *   npx tsx run_mastra_pinecone.ts --mode workspace --split open --workers 4
 *   npx tsx run_mastra_pinecone.ts --mode rag --workers 4
 *   npx tsx run_mastra_pinecone.ts --mode workspace --workers 4
 */
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import dotenv from "dotenv";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "../../..");
dotenv.config({ path: path.join(ROOT, ".env") });

import { Agent } from "@mastra/core/agent";
import { Workspace, LocalFilesystem, WORKSPACE_TOOLS } from "@mastra/core/workspace";
import { PineconeVector } from "@mastra/pinecone";
import { createVectorQueryTool } from "@mastra/rag";
import { anthropic } from "@ai-sdk/anthropic";
import { openai } from "@ai-sdk/openai";
import { embed } from "ai";
import { createVertesiaContextTools } from "./vertesia_tools.js";

const REFERENCE_DATE = "23 November 2026";
const DEFAULT_QUESTIONS = path.join(ROOT, "docs/data/questions.json");
const DEFAULT_DOCUMENTS = path.join(ROOT, "docs/data/documents.json");
const DEFAULT_TEXT_DIR = path.join(ROOT, "runs/mastra-workspace-text");
const DEFAULT_OUT_DIR = path.join(ROOT, "runs");
const INDEX_NAME = process.env.PINECONE_INDEX || "papertrailv21";
const EMBED_MODEL = "text-embedding-3-small";

interface Question {
  id: string;
  kind: number;
  split: string;
  hardcore?: boolean;
  question: string;
}

interface AnswerEntry {
  id: string;
  answer: string;
  seconds: number | null;
  hit_time_limit: boolean;
  input_tokens?: number | null;
  cached_input_tokens?: number | null;
  output_tokens?: number | null;
  reasoning_tokens?: number | null;
  llm_calls?: number | null;
  tool_calls?: number | null;
  sources?: string[];
  error?: string | null;
}

interface SubmissionFile {
  system: Record<string, any>;
  answers: AnswerEntry[];
}

function parseArgs(argv: string[]) {
  const opts: Record<string, string> = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const key = a.slice(2);
      const val = argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[++i] : "true";
      opts[key] = val;
    }
  }
  const mode = (opts.mode || "rag") as "rag" | "workspace" | "vertesia";
  if (mode !== "rag" && mode !== "workspace" && mode !== "vertesia") {
    throw new Error(`Invalid --mode ${mode}; expected "rag", "workspace", or "vertesia"`);
  }
  const model = opts.model || "claude-opus-5-5";
  const effort = opts.effort || "medium";
  const workers = Number(opts.workers || "4");
  const timeLimit = Number(opts["time-limit"] || "3600");
  const maxSteps = Number(opts["max-steps"] || (mode === "rag" ? "40" : "80"));
  const split = opts.split || "";
  const ids = opts.ids ? opts.ids.split(",").map((s) => s.trim()).filter(Boolean) : [];
  const outDir = path.resolve(opts["out-dir"] || DEFAULT_OUT_DIR);
  const vertesiaUrl = opts["vertesia-url"] || "https://api.dev1.vertesia.io";
  const vertesiaProfile = opts["vertesia-profile"] || "dev1-api";
  const systemId =
    opts["system-id"] ||
    (mode === "rag"
      ? "mastra-pinecone-rag-opus-5.5-medium-v21"
      : mode === "workspace"
        ? "mastra-workspace-pinecone-opus-5.5-medium-v21"
        : "mastra-vertesia-opus-5.5-medium-v21");
  return { mode, model, effort, workers, timeLimit, maxSteps, split, ids, outDir, systemId, vertesiaUrl, vertesiaProfile };
}

function buildInstructions(mode: "rag" | "workspace" | "vertesia"): string {
  if (mode === "vertesia") {
    return (
      `Treat today as ${REFERENCE_DATE}. ` +
      `You are answering an enterprise benchmark question strictly from a 9,832-document NASA library ` +
      `indexed in the Vertesia context layer, accessed exclusively through the four read-only Vertesia tools ` +
      `(\`vertesia_list_content_types\`, \`vertesia_get_content_type\`, \`vertesia_search_documents\`, \`vertesia_fetch_document\`).\n` +
      `Rules:\n` +
      `1. Answer ONLY from evidence retrieved from the Vertesia context layer. Do NOT use outside knowledge.\n` +
      `2. Start by checking \`vertesia_list_content_types\` and \`vertesia_get_content_type\` when you need structured field names for filtering, counting, or aggregating.\n` +
      `3. Use \`vertesia_search_documents\` strategically:\n` +
      `   - Use \`dsl\` mode with native Elasticsearch/OpenSearch \`query\` + \`aggs\` (and \`size: 0\` or paged \`size\`) for exact counts, totals, date ranges, and structured property filters, as well as \`match_phrase\` over \`text\`.\n` +
      `   - Remember that some files (e.g., scans, backups, older agreements) may be classified as \`GenericDocument\` or have missing extracted properties — cross-check with \`full_text\` / \`text\` searches as well as structured property queries.\n` +
      `4. Use \`vertesia_fetch_document\` to read full relevant documents or verify exact clauses, modifications, dates, and numbers directly in the source text before finalizing your answer.\n` +
      `5. Cite exact filenames/locations from the retrieved documents. If after thorough searching the answer is genuinely absent from the library, clearly state that rather than guessing.`
    );
  }
  if (mode === "rag") {
    return (
      `Treat today as ${REFERENCE_DATE}. ` +
      `You are answering an enterprise benchmark question strictly from a 9,832-document NASA library ` +
      `indexed in Pinecone Serverless (index "${INDEX_NAME}"), accessed exclusively through the \`pinecone_search\` vector query tool.\n` +
      `Rules:\n` +
      `1. Answer ONLY from evidence returned by \`pinecone_search\`. Do NOT use outside knowledge.\n` +
      `2. Issue multiple targeted \`pinecone_search\` queries (varying keywords, agreement/contract numbers, partner names, or folder terms; use higher \`topK\` such as 20–50 when counting, listing, or verifying across multiple documents) before writing your final answer.\n` +
      `3. Each retrieved chunk starts with \`[File: <path>]\` and carries \`path\` and \`top_folder\` metadata. Cite exact file paths when referencing evidence.\n` +
      `4. For counts, lists, totals, or exact dates/clauses, verify carefully across retrieved chunks. If the answer cannot be confirmed from the retrieved evidence, clearly state what is missing rather than guessing.`
    );
  }
  return (
    `Treat today as ${REFERENCE_DATE}. ` +
    `You are answering an enterprise benchmark question strictly from a 9,832-document NASA library ` +
    `mounted read-only in a Mastra Workspace (plain-text extractions under the exact raw folder tree, with \`.txt\` appended to each original filename) ` +
    `plus a Pinecone Serverless semantic index ("${INDEX_NAME}") available via \`mastra_workspace_search\`.\n` +
    `Rules:\n` +
    `1. Answer ONLY from documents in this workspace. Do NOT use outside knowledge.\n` +
    `2. Combine tools strategically:\n` +
    `   - Use \`mastra_workspace_search\` for semantic search across the Pinecone index.\n` +
    `   - Use \`mastra_workspace_grep\` for exact keyword, agreement number, contract ID, or phrase searches across files.\n` +
    `   - Use \`mastra_workspace_list_files\` to browse directories and verify complete file inventories for counting/listing questions.\n` +
    `   - Use \`mastra_workspace_read_file\` to read full relevant documents or clauses rather than relying only on short snippets.\n` +
    `3. Cite exact original library paths (strip the trailing \`.txt\`, e.g., \`Agreements/Active/HQ/...pdf\`).\n` +
    `4. If after thorough searching and reading the answer is genuinely absent from the library, say so clearly rather than guessing.`
  );
}

function atomicWriteJson(filePath: string, data: unknown) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = filePath + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), "utf-8");
  fs.renameSync(tmp, filePath);
}

function isDone(a: AnswerEntry | undefined): boolean {
  if (!a) return false;
  return Boolean((a.answer || "").trim()) || Boolean(a.hit_time_limit);
}

function extractPathsFromText(blob: string, validPaths: Set<string>): string[] {
  const found: string[] = [];
  for (const p of validPaths) {
    if (blob.includes(p)) found.push(p);
  }
  return found;
}

async function runOne(
  agent: Agent,
  q: Question,
  maxSteps: number,
  timeLimitS: number,
  effort: string,
  validPaths: Set<string>,
): Promise<AnswerEntry> {
  const t0 = Date.now();
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(new Error(`Hard timeout after ${timeLimitS}s`)), timeLimitS * 1000);

  try {
    const res = await agent.generate(q.question, {
      maxSteps,
      abortSignal: ac.signal,
      providerOptions: {
        anthropic: {
          effort: effort as "low" | "medium" | "high" | "xhigh" | "max",
          thinking: { type: "adaptive" },
          cacheControl: { type: "ephemeral" },
        },
      },
    });
    clearTimeout(timer);

    const seconds = Math.round(((Date.now() - t0) / 1000) * 10) / 10;
    const steps = res.steps || [];
    let toolCalls = 0;
    const sourcesSet = new Set<string>();

    for (const st of steps) {
      const tcs = (st as any).toolCalls || [];
      toolCalls += tcs.length;
      const trs = (st as any).toolResults || [];
      for (const tr of trs) {
        const raw = JSON.stringify(tr);
        for (const p of extractPathsFromText(raw, validPaths)) {
          sourcesSet.add(p);
        }
      }
    }

    const totalUsage: any = (res as any).totalUsage || res.usage || {};
    const inputTokens =
      typeof totalUsage.inputTokens === "number" ? totalUsage.inputTokens : null;
    const cachedInputTokens =
      typeof totalUsage.cachedInputTokens === "number" ? totalUsage.cachedInputTokens : 0;
    const outputTokens =
      typeof totalUsage.outputTokens === "number" ? totalUsage.outputTokens : null;
    const reasoningTokens =
      typeof totalUsage.reasoningTokens === "number" ? totalUsage.reasoningTokens : null;

    let answer = (res.text || "").trim();
    if (!answer && steps.length > 0) {
      for (let i = steps.length - 1; i >= 0; i--) {
        const t = String((steps[i] as any).text || "").trim();
        if (t) {
          answer = t;
          break;
        }
      }
    }

    // If the agent exhausted maxSteps mid-tool-loop with no final text, run one tool-free synthesis turn
    let extraSteps = 0;
    let extraIn = 0;
    let extraCached = 0;
    let extraOut = 0;
    if (!answer && steps.length >= maxSteps && !ac.signal.aborted) {
      const responseMessages = (res as any).response?.messages || [];
      if (responseMessages.length > 0) {
        const synthAgent = new Agent({
          id: `${agent.id}-synth`,
          name: `${agent.name} Synthesis`,
          instructions:
            `Treat today as ${REFERENCE_DATE}. You have reached the maximum tool-call budget. ` +
            `Synthesize the most complete, accurate final answer possible from the tool results already gathered in the conversation. ` +
            `Cite exact file paths and clearly note if any part could not be verified.`,
          model: (agent as any).model,
        });
        const synthRes = await synthAgent.generate(
          [
            { role: "user", content: q.question },
            ...responseMessages,
            {
              role: "user",
              content:
                "You have reached the tool call limit. Do not call any more tools — write your final, well-structured answer now based strictly on the evidence you already retrieved.",
            },
          ],
          {
            maxSteps: 1,
            abortSignal: ac.signal,
            providerOptions: {
              anthropic: {
                effort: effort as "low" | "medium" | "high" | "xhigh" | "max",
                thinking: { type: "adaptive" },
                cacheControl: { type: "ephemeral" },
              },
            },
          },
        );
        answer = (synthRes.text || "").trim();
        const su: any = (synthRes as any).totalUsage || synthRes.usage || {};
        extraSteps = 1;
        extraIn = typeof su.inputTokens === "number" ? su.inputTokens : 0;
        extraCached = typeof su.cachedInputTokens === "number" ? su.cachedInputTokens : 0;
        extraOut = typeof su.outputTokens === "number" ? su.outputTokens : 0;
      }
    }

    return {
      id: q.id,
      answer,
      seconds: Math.round(((Date.now() - t0) / 1000) * 10) / 10,
      hit_time_limit: false,
      input_tokens: inputTokens != null ? inputTokens + extraIn : null,
      cached_input_tokens: cachedInputTokens + extraCached,
      output_tokens: outputTokens != null ? outputTokens + extraOut : null,
      reasoning_tokens: reasoningTokens,
      llm_calls: (steps.length || 1) + extraSteps,
      tool_calls: toolCalls,
      sources: [...sourcesSet].sort(),
      error: answer ? null : "empty_answer",
    };
  } catch (e: any) {
    clearTimeout(timer);
    const seconds = Math.round(((Date.now() - t0) / 1000) * 10) / 10;
    const hitLimit = ac.signal.aborted || seconds >= timeLimitS - 2;
    return {
      id: q.id,
      answer: "",
      seconds,
      hit_time_limit: hitLimit,
      error: hitLimit ? `timeout_${timeLimitS}s` : String(e?.message || e).slice(0, 400),
    };
  }
}

async function main() {
  const cfg = parseArgs(process.argv.slice(2));
  if (!process.env.ANTHROPIC_API_KEY) throw new Error("ANTHROPIC_API_KEY missing in .env");
  if (cfg.mode !== "vertesia") {
    if (!process.env.PINECONE_API_KEY) throw new Error("PINECONE_API_KEY missing in .env");
    if (!process.env.OPENAI_API_KEY) throw new Error("OPENAI_API_KEY missing in .env");
  }

  const allQuestions: Question[] = JSON.parse(fs.readFileSync(DEFAULT_QUESTIONS, "utf-8"));
  const allDocs: { path: string }[] = JSON.parse(fs.readFileSync(DEFAULT_DOCUMENTS, "utf-8"));
  const validPaths = new Set(allDocs.map((d) => d.path));

  let targetQuestions = allQuestions;
  if (cfg.ids.length > 0) {
    const idSet = new Set(cfg.ids);
    targetQuestions = allQuestions.filter((q) => idSet.has(q.id));
  } else if (cfg.split) {
    targetQuestions = allQuestions.filter((q) => q.split === cfg.split);
  }

  let agent: Agent;
  if (cfg.mode === "vertesia") {
    const vTools = createVertesiaContextTools({
      serverUrl: cfg.vertesiaUrl,
      profile: cfg.vertesiaProfile,
      apiKey: process.env.VERTESIA_API_KEY,
    });
    console.log(`Connected to Vertesia context layer (${cfg.vertesiaUrl}, profile=${cfg.vertesiaProfile})`);
    agent = new Agent({
      id: "paper-trail-mastra-vertesia",
      name: "Mastra + Vertesia Context Layer Agent",
      instructions: buildInstructions("vertesia"),
      model: anthropic(cfg.model),
      tools: vTools,
    });
  } else {
    const pinecone = new PineconeVector({
      id: "pinecone",
      apiKey: process.env.PINECONE_API_KEY!,
      cloud: "aws",
      region: "us-east-1",
    });

    const idxStats = await pinecone.describeIndex({ indexName: INDEX_NAME });
    console.log(`Connected to Pinecone index "${INDEX_NAME}" (vectors=${idxStats.count ?? "?"})`);

    if (cfg.mode === "rag") {
      const pineconeSearchTool = createVectorQueryTool({
        id: "pinecone_search",
        description:
          "Semantic vector search over the 9,832-document NASA library stored in Pinecone Serverless. " +
          "Returns topK matching chunks with exact file path metadata (`path`, `top_folder`, `filename`). " +
          "Supports optional Pinecone metadata filter JSON (e.g. `{\"top_folder\": \"Agreements\"}`).",
        vectorStore: pinecone as any,
        indexName: INDEX_NAME,
        model: openai.embedding(EMBED_MODEL),
        enableFilter: true,
        includeSources: false,
      });
      agent = new Agent({
        id: "paper-trail-mastra-pinecone-rag",
        name: "Mastra Pinecone RAG Agent",
        instructions: buildInstructions("rag"),
        model: anthropic(cfg.model),
        tools: { pinecone_search: pineconeSearchTool },
      });
    } else {
      const workspace = new Workspace({
        id: "papertrail-workspace",
        filesystem: new LocalFilesystem({
          basePath: DEFAULT_TEXT_DIR,
          readOnly: true,
        }),
        vectorStore: pinecone as any,
        searchIndexName: INDEX_NAME,
        embedder: async (text: string) => {
          const { embedding } = await embed({
            model: openai.embedding(EMBED_MODEL),
            value: text,
          });
          return embedding;
        },
        tools: {
          [WORKSPACE_TOOLS.SEARCH.INDEX]: { enabled: false },
        },
      });
      await workspace.init();
      agent = new Agent({
        id: "paper-trail-mastra-workspace-pinecone",
        name: "Mastra Workspace + Pinecone Agent",
        instructions: buildInstructions("workspace"),
        model: anthropic(cfg.model),
        workspace,
      });
    }
  }

  const outPath = path.join(cfg.outDir, `${cfg.systemId}.json`);
  const today = new Date().toISOString().slice(0, 10);

  let sub: SubmissionFile;
  if (fs.existsSync(outPath)) {
    sub = JSON.parse(fs.readFileSync(outPath, "utf-8"));
    // Ensure all 150 question slots exist in canonical order
    const byId = new Map(sub.answers.map((a) => [a.id, a]));
    sub.answers = allQuestions.map(
      (q) => byId.get(q.id) || { id: q.id, answer: "", seconds: null, hit_time_limit: false },
    );
  } else {
    sub = {
      system: {
        name:
          cfg.mode === "rag"
            ? "Mastra Agent + Pinecone · Claude Opus 5.5 medium"
            : cfg.mode === "workspace"
              ? "Mastra Workspace + Pinecone · Claude Opus 5.5 medium"
              : "Mastra + Vertesia context layer · Claude Opus 5.5 medium",
        harness: "Mastra",
        harness_version:
          cfg.mode === "vertesia"
            ? "@mastra/core@1.89.0, @vertesia/client@1.6.0"
            : "@mastra/core@1.89.0, @mastra/rag@2.8.3, @mastra/pinecone@1.1.5",
        model: cfg.model,
        reasoning_effort: cfg.effort,
        content_system:
          cfg.mode === "rag"
            ? "Pinecone Serverless"
            : cfg.mode === "workspace"
              ? "Mastra Workspace + Pinecone"
              : "Vertesia",
        retrieval:
          cfg.mode === "rag"
            ? `Mastra @mastra/rag createVectorQueryTool over Pinecone Serverless (${INDEX_NAME}, ${EMBED_MODEL} 1536-dim, recursive 1800/200 chunks, raw path metadata)`
            : cfg.mode === "workspace"
              ? `Mastra Workspace read-only LocalFilesystem (list_files, read_file, file_stat, grep) + Pinecone Serverless vector search (${INDEX_NAME}, ${EMBED_MODEL} 1536-dim)`
              : "Vertesia context layer via @vertesia/client read-only tools (list_content_types, get_content_type, search_documents with hybrid/OpenSearch DSL, fetch_document)",
        run_date: today,
        trials_per_question: 1,
        max_steps: cfg.maxSteps,
        ingestion:
          cfg.mode === "vertesia"
            ? {
                no_human_categorization: true,
                schema_mode: "auto",
                description:
                  "Library synced into Vertesia project; automatic intake classification and extraction (same Vertesia context layer used by Vertesia Agent System rows).",
              }
            : {
                no_human_categorization: true,
                schema_mode: "auto",
                description:
                  "Raw-only local text extraction (pdftotext + tesseract OCR for scanned PDFs/images) of the exact 9,832 NASA manifest files, recursively chunked (1800 chars, 200 overlap) with raw path metadata only into Pinecone Serverless (text-embedding-3-small 1536-dim). Zero manual categorization or metadata edits.",
              },
      },
      answers: allQuestions.map((q) => ({ id: q.id, answer: "", seconds: null, hit_time_limit: false })),
    };
  }

  const byId = new Map(sub.answers.map((a) => [a.id, a]));
  const todo = targetQuestions.filter((q) => !isDone(byId.get(q.id)));

  console.log(
    `[${cfg.systemId}] mode=${cfg.mode} model=${cfg.model} effort=${cfg.effort} maxSteps=${cfg.maxSteps} workers=${cfg.workers} | todo=${todo.length}/${targetQuestions.length} -> ${outPath}`,
  );
  if (todo.length === 0) {
    console.log("All target questions already completed!");
    return;
  }

  let cursor = 0;
  let completed = 0;
  const tStart = Date.now();

  async function worker(wId: number) {
    while (true) {
      const idx = cursor++;
      if (idx >= todo.length) return;
      const q = todo[idx];
      const res = await runOne(agent, q, cfg.maxSteps, cfg.timeLimit, cfg.effort, validPaths);
      byId.set(q.id, res);
      sub.answers = allQuestions.map((qq) => byId.get(qq.id)!);
      atomicWriteJson(outPath, sub);
      completed++;
      const cachePct =
        res.input_tokens && res.input_tokens > 0
          ? Math.round(((res.cached_input_tokens || 0) * 100) / res.input_tokens)
          : 0;
      console.log(
        `[${completed}/${todo.length}] w${wId} ${q.id} | ${res.seconds}s | steps=${res.llm_calls ?? "-"} tools=${res.tool_calls ?? "-"} | in=${res.input_tokens ?? "-"} (${cachePct}% cached) out=${res.output_tokens ?? "-"} | len=${res.answer.length}${res.error ? ` ERR=${res.error}` : ""}`,
      );
    }
  }

  await Promise.all(Array.from({ length: cfg.workers }, (_, i) => worker(i + 1)));
  console.log(
    `DONE [${cfg.systemId}]: ${completed} questions in ${((Date.now() - tStart) / 60000).toFixed(1)}m -> ${outPath}`,
  );
}

main().catch((e) => {
  console.error("FATAL:", e);
  process.exit(1);
});
