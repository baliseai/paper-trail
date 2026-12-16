#!/usr/bin/env tsx
/**
 * Paper Trail v2.1 Raw-Only Ingestion into Pinecone Serverless via @mastra/rag + @mastra/pinecone.
 *
 * Reads the exact 9,832 manifest paths from docs/data/documents.json and their local text
 * extractions from runs/mastra-workspace-text/<path>.txt (produced by extract_corpus.py),
 * chunks each document with Mastra's MDocument recursive chunker (maxSize=1800, overlap=200),
 * embeds with OpenAI text-embedding-3-small (1536-dim), and upserts to Pinecone index
 * `papertrailv21` with raw path metadata only (zero manual categorization or schema authoring).
 *
 * Resumable via runs/mastra-pinecone-ingest-state.json.
 */
import crypto from "crypto";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import dotenv from "dotenv";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "../../..");
dotenv.config({ path: path.join(ROOT, ".env") });

import { PineconeVector } from "@mastra/pinecone";
import { Pinecone } from "@pinecone-database/pinecone";
import { MDocument } from "@mastra/rag";
import { openai } from "@ai-sdk/openai";
import { embedMany } from "ai";

const MANIFEST_PATH = path.join(ROOT, "docs/data/documents.json");
const TEXT_DIR = path.join(ROOT, "runs/mastra-workspace-text");
const STATE_PATH = path.join(ROOT, "runs/mastra-pinecone-ingest-state.json");

const INDEX_NAME = process.env.PINECONE_INDEX || "papertrailv21";
const EMBED_MODEL = "text-embedding-3-small";
const EMBED_DIM = 1536;
const CHUNK_SIZE = 1800;
const CHUNK_OVERLAP = 200;
const MAX_CHUNK_CHARS = 3800; // safe margin under OpenAI 8191-token single-input limit & Pinecone 40KB metadata cap
const EMBED_BATCH_MAX_ITEMS = 512;
const EMBED_BATCH_MAX_CHARS = 240_000;
const UPSERT_BATCH_SIZE = 60;
const MAX_PINECONE_INFLIGHT = 6;

class Semaphore {
  private avail: number;
  private queue: (() => void)[] = [];
  constructor(n: number) {
    this.avail = n;
  }
  async run<T>(fn: () => Promise<T>): Promise<T> {
    if (this.avail > 0) {
      this.avail--;
    } else {
      await new Promise<void>((res) => this.queue.push(res));
    }
    try {
      return await fn();
    } finally {
      const next = this.queue.shift();
      if (next) next();
      else this.avail++;
    }
  }
}

const pineconeSem = new Semaphore(MAX_PINECONE_INFLIGHT);
const CONCURRENCY = Number(process.env.INGEST_WORKERS || "4");

interface ManifestDoc {
  path: string;
}

interface ChunkItem {
  id: string;
  text: string;
  metadata: {
    id: string;
    text: string;
    path: string;
    top_folder: string;
    filename: string;
    chunk_index: number;
    total_chunks: number;
  };
}

interface IngestState {
  indexName: string;
  embedModel: string;
  chunkSize: number;
  chunkOverlap: number;
  completedPaths: string[];
  totalVectors: number;
  skippedEmpty: number;
  updatedAt: string;
}

function loadState(): IngestState {
  if (fs.existsSync(STATE_PATH)) {
    return JSON.parse(fs.readFileSync(STATE_PATH, "utf-8"));
  }
  return {
    indexName: INDEX_NAME,
    embedModel: EMBED_MODEL,
    chunkSize: CHUNK_SIZE,
    chunkOverlap: CHUNK_OVERLAP,
    completedPaths: [],
    totalVectors: 0,
    skippedEmpty: 0,
    updatedAt: new Date().toISOString(),
  };
}

function saveState(state: IngestState) {
  state.updatedAt = new Date().toISOString();
  const tmp = STATE_PATH + ".tmp";
  fs.mkdirSync(path.dirname(STATE_PATH), { recursive: true });
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2), "utf-8");
  fs.renameSync(tmp, STATE_PATH);
}

async function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

async function withRetry<T>(fn: () => Promise<T>, label: string, maxAttempts = 6): Promise<T> {
  let err: unknown;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      return await fn();
    } catch (e) {
      err = e;
      const delay = Math.min(30_000, 1000 * Math.pow(2, attempt - 1) + Math.random() * 500);
      console.warn(`[retry ${attempt}/${maxAttempts}] ${label}: ${String(e).slice(0, 200)} — waiting ${Math.round(delay)}ms`);
      await sleep(delay);
    }
  }
  throw err;
}

async function chunkFile(relPath: string): Promise<ChunkItem[]> {
  const txtPath = path.join(TEXT_DIR, `${relPath}.txt`);
  if (!fs.existsSync(txtPath)) {
    throw new Error(`Missing extracted text file: ${txtPath}`);
  }
  const raw = fs.readFileSync(txtPath, "utf-8").trim();
  if (!raw) return [];

  const doc = MDocument.fromText(raw, { path: relPath });
  const chunks = await doc.chunk({
    strategy: "recursive",
    maxSize: CHUNK_SIZE,
    overlap: CHUNK_OVERLAP,
  });

  const parts = relPath.split("/");
  const topFolder = parts.length > 1 ? parts[0] : "";
  const filename = parts[parts.length - 1] || relPath;
  const hash = crypto.createHash("sha1").update(relPath).digest("hex").slice(0, 16);

  const items: ChunkItem[] = [];
  const total = chunks.length;
  for (let i = 0; i < total; i++) {
    const body = (chunks[i].text || "").trim();
    if (!body) continue;
    const prefix = `[File: ${relPath}]\n`;
    const fullText = (prefix + body).slice(0, MAX_CHUNK_CHARS);
    const id = `${hash}_${i}`;
    items.push({
      id,
      text: fullText,
      metadata: {
        id,
        text: fullText,
        path: relPath,
        top_folder: topFolder,
        filename,
        chunk_index: i,
        total_chunks: total,
      },
    });
  }
  return items;
}

async function embedAndUpsertBatch(
  host: string,
  apiKey: string,
  items: ChunkItem[],
): Promise<number> {
  if (items.length === 0) return 0;

  // Sub-batch embeddings to respect token/item limits
  const allEmbeddings: number[][] = [];
  let cursor = 0;
  while (cursor < items.length) {
    const batch: ChunkItem[] = [];
    let chars = 0;
    while (cursor < items.length && batch.length < EMBED_BATCH_MAX_ITEMS) {
      const next = items[cursor];
      if (batch.length > 0 && chars + next.text.length > EMBED_BATCH_MAX_CHARS) break;
      batch.push(next);
      chars += next.text.length;
      cursor++;
    }
    const { embeddings } = await withRetry(
      () =>
        embedMany({
          model: openai.embedding(EMBED_MODEL),
          values: batch.map((b) => b.text),
        }),
      `embedMany(${batch.length} chunks)`,
    );
    for (const vec of embeddings) allEmbeddings.push(vec);
  }

  // Upsert directly to Pinecone data-plane host bounded by a global semaphore (prevents uplink saturation)
  const upsertPromises: Promise<void>[] = [];
  for (let i = 0; i < items.length; i += UPSERT_BATCH_SIZE) {
    const slice = items.slice(i, i + UPSERT_BATCH_SIZE);
    const vecs = allEmbeddings.slice(i, i + UPSERT_BATCH_SIZE);
    const payload = JSON.stringify({
      vectors: slice.map((s, j) => ({ id: s.id, values: vecs[j], metadata: s.metadata })),
    });
    upsertPromises.push(
      pineconeSem.run(() =>
        withRetry(async () => {
          const resp = await fetch(`https://${host}/vectors/upsert`, {
            method: "POST",
            headers: { "Api-Key": apiKey, "Content-Type": "application/json" },
            body: payload,
            signal: AbortSignal.timeout(45_000),
          });
          if (!resp.ok) {
            const txt = await resp.text();
            throw new Error(`HTTP ${resp.status}: ${txt.slice(0, 200)}`);
          }
        }, `pinecone.upsert(${slice.length} vecs)`),
      ),
    );
  }
  await Promise.all(upsertPromises);
  return items.length;
}

async function main() {
  if (!process.env.PINECONE_API_KEY) throw new Error("PINECONE_API_KEY missing in .env");
  if (!process.env.OPENAI_API_KEY) throw new Error("OPENAI_API_KEY missing in .env");

  const docs: ManifestDoc[] = JSON.parse(fs.readFileSync(MANIFEST_PATH, "utf-8"));
  const state = loadState();
  const doneSet = new Set(state.completedPaths);
  const remaining = docs.map((d) => d.path).filter((p) => !doneSet.has(p));

  const pinecone = new PineconeVector({
    id: "pinecone",
    apiKey: process.env.PINECONE_API_KEY,
    cloud: "aws",
    region: "us-east-1",
  });

  const existing = await pinecone.listIndexes();
  if (!existing.includes(INDEX_NAME)) {
    console.log(`Creating Pinecone Serverless index "${INDEX_NAME}" (dim=${EMBED_DIM}, cosine, aws/us-east-1)...`);
    await pinecone.createIndex({
      indexName: INDEX_NAME,
      dimension: EMBED_DIM,
      metric: "cosine",
    });
    // Wait briefly for Serverless index readiness
    for (let i = 0; i < 30; i++) {
      try {
        await pinecone.describeIndex({ indexName: INDEX_NAME });
        break;
      } catch {
        await sleep(2000);
      }
    }
    console.log(`Index "${INDEX_NAME}" ready.`);
  } else {
    const stats = await pinecone.describeIndex({ indexName: INDEX_NAME });
    console.log(`Using existing Pinecone index "${INDEX_NAME}" (count=${stats.count ?? "unknown"}).`);
  }

  console.log(
    `Ingesting ${remaining.length} remaining files (of ${docs.length} total; ${doneSet.size} already done, ${state.totalVectors} vectors).`,
  );
  if (remaining.length === 0) {
    const stats = await pinecone.describeIndex({ indexName: INDEX_NAME });
    console.log("Already complete! Index stats:", JSON.stringify(stats));
    return;
  }

  const pcClient = new Pinecone({ apiKey: process.env.PINECONE_API_KEY });
  const desc = await pcClient.describeIndex(INDEX_NAME);
  const pcHost = desc.host;
  const pcApiKey = process.env.PINECONE_API_KEY;
  console.log(`Resolved Pinecone data-plane host: ${pcHost}`);

  const t0 = Date.now();
  // Group remaining files into chunks of ~20 files per work unit so embeddings stay well-batched
  const GROUP_FILES = 20;
  const groups: string[][] = [];
  for (let i = 0; i < remaining.length; i += GROUP_FILES) {
    groups.push(remaining.slice(i, i + GROUP_FILES));
  }

  let groupIdx = 0;
  let processedSinceSave = 0;
  let newlyDone = 0;
  let newlyVecs = 0;

  async function worker(workerId: number) {
    while (true) {
      const idx = groupIdx++;
      if (idx >= groups.length) return;
      const fileGroup = groups[idx];
      const allItems: ChunkItem[] = [];
      let emptyCount = 0;
      for (const relPath of fileGroup) {
        const items = await chunkFile(relPath);
        if (items.length === 0) emptyCount++;
        else allItems.push(...items);
      }
      const nVecs = await embedAndUpsertBatch(pcHost, pcApiKey, allItems);
      for (const relPath of fileGroup) {
        doneSet.add(relPath);
        state.completedPaths.push(relPath);
      }
      state.totalVectors += nVecs;
      state.skippedEmpty += emptyCount;
      newlyDone += fileGroup.length;
      newlyVecs += nVecs;
      processedSinceSave += fileGroup.length;

      if (processedSinceSave >= 60 || doneSet.size === docs.length) {
        processedSinceSave = 0;
        saveState(state);
        const elapsedS = (Date.now() - t0) / 1000;
        const rate = newlyDone / Math.max(1, elapsedS);
        const etaM = (docs.length - doneSet.size) / Math.max(0.01, rate) / 60;
        console.log(
          `[w${workerId}] ${doneSet.size}/${docs.length} files | +${newlyVecs} vecs (total ${state.totalVectors}) | ${rate.toFixed(1)} files/s | ETA ${etaM.toFixed(1)}m`,
        );
      }
    }
  }

  await Promise.all(Array.from({ length: CONCURRENCY }, (_, i) => worker(i + 1)));
  saveState(state);

  const finalStats = await pinecone.describeIndex({ indexName: INDEX_NAME });
  console.log(
    `INGESTION COMPLETE in ${((Date.now() - t0) / 60000).toFixed(1)}m: files=${doneSet.size}/${docs.length}, vectors=${state.totalVectors}, empty=${state.skippedEmpty}, pinecone_stats=${JSON.stringify(finalStats)}`,
  );
}

main().catch((e) => {
  console.error("FATAL:", e);
  process.exit(1);
});
