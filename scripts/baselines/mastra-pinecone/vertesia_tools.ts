/**
 * Read-only Vertesia Context Layer tools for Mastra (`@mastra/core/tools` + `@vertesia/client`).
 *
 * Wraps the exact 4 canonical read-only context-layer operations exposed by Vertesia's MCP server:
 *   1. vertesia_list_content_types  (discover auto-extracted document types)
 *   2. vertesia_get_content_type    (inspect extracted JSON schema & property names)
 *   3. vertesia_search_documents    (hybrid vector/full-text/name search + native OpenSearch DSL & aggs)
 *   4. vertesia_fetch_document      (read extracted properties and/or full/ranged/grepped document text)
 *
 * Uses standard `@vertesia/client` bearer auth (refreshed automatically from CLI profile or VERTESIA_API_KEY)
 * so headless server-side Mastra agents work without interactive OAuth flows.
 */
import { execSync } from "child_process";
import { createTool } from "@mastra/core/tools";
import { VertesiaClient } from "@vertesia/client";
import { z } from "zod";

const CHARS_PER_TOKEN = 4;
// Benchmark hygiene: exclude stray test-output objects created after the 2026-11-23 library sync
const BENCHMARK_CUTOFF_ISO = process.env.VERTESIA_CUTOFF_ISO || "2026-11-25T00:00:00Z";

export interface VertesiaToolConfig {
  serverUrl: string;
  profile?: string;
  apiKey?: string;
}

class TokenClientProvider {
  private token: string;
  private client: VertesiaClient;
  private lastRefresh = 0;

  constructor(private cfg: VertesiaToolConfig) {
    this.token = this.fetchToken();
    this.client = this.buildClient(this.token);
  }

  private fetchToken(): string {
    if (this.cfg.apiKey) return this.cfg.apiKey;
    const prof = this.cfg.profile || "dev1-api";
    try {
      return execSync(`vertesia -p ${prof} auth token`, { encoding: "utf-8" }).trim();
    } catch {
      execSync(`vertesia -p ${prof} auth refresh`, { stdio: "ignore" });
      return execSync(`vertesia -p ${prof} auth token`, { encoding: "utf-8" }).trim();
    }
  }

  private buildClient(token: string): VertesiaClient {
    return new VertesiaClient({
      serverUrl: this.cfg.serverUrl,
      storeUrl: this.cfg.serverUrl,
      apikey: token,
    });
  }

  refresh(): VertesiaClient {
    const now = Date.now();
    if (!this.cfg.apiKey && now - this.lastRefresh > 15_000) {
      const prof = this.cfg.profile || "dev1-api";
      try {
        execSync(`vertesia -p ${prof} auth refresh`, { stdio: "ignore" });
      } catch {
        // ignore if already refreshing concurrently
      }
      this.token = this.fetchToken();
      this.client = this.buildClient(this.token);
      this.lastRefresh = now;
    }
    return this.client;
  }

  async withClient<T>(fn: (c: VertesiaClient) => Promise<T>): Promise<T> {
    try {
      return await fn(this.client);
    } catch (err: any) {
      const msg = String(err?.message || err || "");
      const status = err?.status || err?.statusCode;
      if (status === 401 || msg.includes("401") || msg.toLowerCase().includes("unauthorized")) {
        const refreshed = this.refresh();
        return await fn(refreshed);
      }
      throw err;
    }
  }
}

function compactProperties(props: Record<string, any> | undefined, maxStr = 300): Record<string, any> {
  if (!props || typeof props !== "object") return {};
  const out: Record<string, any> = {};
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined) continue;
    if (typeof v === "string") {
      out[k] = v.length > maxStr ? v.slice(0, maxStr) + "…" : v;
    } else if (Array.isArray(v)) {
      out[k] = v.slice(0, 15).map((item) =>
        typeof item === "string" && item.length > maxStr ? item.slice(0, maxStr) + "…" : item,
      );
    } else if (typeof v === "object") {
      out[k] = compactProperties(v, maxStr);
    } else {
      out[k] = v;
    }
  }
  return out;
}

function selectFields(source: any, select: string): Record<string, any> {
  const picked: Record<string, any> = {};
  if (!source || typeof source !== "object") return picked;
  for (const fieldPath of select.split(/[\s,]+/).filter(Boolean)) {
    const keys = fieldPath.split(".");
    let val: any = source;
    for (const k of keys) val = val && typeof val === "object" ? val[k] : undefined;
    if (val === undefined && keys[0] === "properties" && source.properties && typeof source.properties === "object") {
      val = source.properties[keys.slice(1).join(".")];
    }
    if (val === undefined) continue;
    let target = picked;
    for (let i = 0; i < keys.length - 1; i++) {
      if (!target[keys[i]] || typeof target[keys[i]] !== "object") target[keys[i]] = {};
      target = target[keys[i]];
    }
    target[keys[keys.length - 1]] = val;
  }
  return picked;
}

function summarizeDoc(item: any, compact = true) {
  return {
    id: item.id,
    name: item.name,
    type: item.type?.name ?? item.type ?? null,
    location: item.location ?? null,
    created_at: item.created_at ?? null,
    properties: compact ? compactProperties(item.properties) : (item.properties ?? {}),
  };
}

function applyCutoffToDsl(dsl: Record<string, any>): Record<string, any> {
  if (!BENCHMARK_CUTOFF_ISO) return dsl;
  const cutoffFilter = { range: { created_at: { lte: BENCHMARK_CUTOFF_ISO } } };
  const origQuery = dsl.query;
  if (!origQuery) {
    return { ...dsl, query: { bool: { filter: [cutoffFilter] } } };
  }
  if (origQuery.bool) {
    const existingFilter = origQuery.bool.filter;
    const filters = Array.isArray(existingFilter)
      ? [...existingFilter, cutoffFilter]
      : existingFilter
        ? [existingFilter, cutoffFilter]
        : [cutoffFilter];
    return { ...dsl, query: { ...origQuery, bool: { ...origQuery.bool, filter: filters } } };
  }
  return {
    ...dsl,
    query: { bool: { must: [origQuery], filter: [cutoffFilter] } },
  };
}

function isPreCutoff(item: any): boolean {
  if (!BENCHMARK_CUTOFF_ISO || !item?.created_at) return true;
  return String(item.created_at) <= BENCHMARK_CUTOFF_ISO;
}

export function createVertesiaContextTools(cfg: VertesiaToolConfig) {
  const provider = new TokenClientProvider(cfg);

  const vertesia_list_content_types = createTool({
    id: "vertesia_list_content_types",
    description:
      "List all auto-extracted document content types (e.g., NASA Partnership Agreement, NASA Directive, NASA OIG Report) " +
      "available in the Vertesia context layer. Call this first to learn exact type names and IDs.",
    inputSchema: z.object({}),
    execute: async () => {
      return await provider.withClient(async (client) => {
        const types = await client.types.catalog.list();
        return {
          content_types: (types || []).map((t: any) => ({
            id: t.id,
            name: t.name,
            description: t.description ?? "",
          })),
        };
      });
    },
  });

  const vertesia_get_content_type = createTool({
    id: "vertesia_get_content_type",
    description:
      "Inspect the exact extracted JSON schema (property names, types, enums, descriptions) for a document content type by its id. " +
      "Use these exact property names under `properties.<field>` when writing structured DSL queries or aggregations.",
    inputSchema: z.object({
      id: z.string().describe("Content type ID returned by vertesia_list_content_types"),
    }),
    execute: async (input) => {
      return await provider.withClient(async (client) => {
        const t: any = await client.types.retrieve(input.id);
        return {
          id: t.id,
          name: t.name,
          description: t.description ?? "",
          object_schema: t.object_schema ?? null,
        };
      });
    },
  });

  const vertesia_search_documents = createTool({
    id: "vertesia_search_documents",
    description:
      "Search the Vertesia context layer in either Search mode (`query`: hybrid vector/full-text/name/type search) " +
      "or native Elasticsearch/OpenSearch DSL mode (`dsl`: exact filters on `properties.<field>`, `type.name`, `name`, `location`, " +
      "`text` via `match`/`match_phrase`, and exact `aggs` for counts, sums, terms, date histograms, or cardinality). " +
      "Use `dsl` with `aggs` and `size: 0` for exact counts/totals/breakdowns. Results return metadata & extracted properties; " +
      "read full text with `vertesia_fetch_document`.",
    inputSchema: z.object({
      query: z
        .record(z.any())
        .optional()
        .describe(
          "Search mode object: e.g. { full_text: '...', name: '...', type: 'NASA Partnership Agreement', vector: { text: '...' } }. Cannot be combined with dsl.",
        ),
      dsl: z
        .record(z.any())
        .optional()
        .describe(
          "Native Elasticsearch/OpenSearch DSL object with optional keys: query, aggs, size (0..500), from, sort. " +
            "Fields: type.name, name, location, text, properties.<field_name> (and .keyword for exact term/aggs on text fields). Cannot be combined with query.",
        ),
      limit: z.number().int().min(1).max(200).optional().describe("Search mode limit (default 20, max 200)"),
      offset: z.number().int().min(0).optional().describe("Search mode offset (default 0)"),
      select: z.string().optional().describe("Comma-separated fields to project (e.g. 'name,location,properties.agreement_number')"),
    }),
    execute: async (input) => {
      return await provider.withClient(async (client) => {
        if (input.dsl) {
          const dslCopy = applyCutoffToDsl(input.dsl);
          const maxCap = input.select ? 500 : 100;
          if (typeof dslCopy.size === "number" && dslCopy.size > maxCap) {
            dslCopy.size = maxCap;
          }
          const from = typeof dslCopy.from === "number" ? dslCopy.from : 0;
          try {
            const res: any = await (client as any).store.query.execute({ dsl: dslCopy });
            const hits = (res.hits || []).map((h: any) => {
              const base: Record<string, any> = {
                id: h.id,
                score: h.score,
                name: h.source?.name ?? null,
                type: h.source?.type?.name ?? null,
                location: h.source?.location ?? null,
              };
              if (input.select) {
                return { ...base, ...selectFields(h.source, input.select) };
              }
              return { ...base, properties: compactProperties(h.source?.properties) };
            });
            const total = typeof res.total === "number" ? res.total : hits.length;
            const hasMore = from + hits.length < total;
            return {
              mode: "dsl",
              total,
              returned: hits.length,
              from,
              has_more: hasMore,
              ...(hasMore ? { next_from: from + hits.length } : {}),
              total_statement: `${total} documents match in total (exact count); ${hits.length} returned from offset ${from}.`,
              hits,
              aggregations: res.aggregations ?? null,
            };
          } catch (err: any) {
            return {
              mode: "dsl",
              error: String(err?.message || err).slice(0, 600),
              hint: "Check field names via vertesia_get_content_type. Use .keyword for terms aggs on text fields, or match/match_phrase on text.",
            };
          }
        }

        const limit = input.limit ?? 20;
        const offset = input.offset ?? 0;
        const payload: any = {
          query: input.query ?? {},
          limit: limit + 1,
          offset,
          ...(input.select ? { select: input.select } : {}),
        };
        try {
          const res: any = await client.objects.search(payload);
          const clean = (res.results || []).filter(isPreCutoff);
          const hasMore = clean.length > limit;
          const page = clean.slice(0, limit).map(summarizeDoc);
          return {
            mode: "search",
            count: page.length,
            offset,
            has_more: hasMore,
            ...(hasMore ? { next_offset: offset + page.length } : {}),
            documents: page,
            facets: res.facets ?? null,
          };
        } catch (err: any) {
          return {
            mode: "search",
            error: String(err?.message || err).slice(0, 600),
          };
        }
      });
    },
  });

  const vertesia_fetch_document = createTool({
    id: "vertesia_fetch_document",
    description:
      "Read a single indexed document by its id (from search_documents): its extracted structured properties and/or its full text " +
      "(whole, by line_range, or filtered by grep_pattern). Always read key documents to verify clauses, numbers, and dates.",
    inputSchema: z.object({
      id: z.string().describe("Document ID from vertesia_search_documents"),
      mode: z
        .enum(["full", "properties", "content", "grep"])
        .optional()
        .describe("full (properties + text, default), properties (metadata only), content (text only), or grep (matching lines)"),
      line_range: z
        .object({ start: z.number().int().min(1), end: z.number().int().min(1) })
        .optional()
        .describe("Optional 1-based inclusive line range of document text"),
      grep_pattern: z.string().optional().describe("Case-insensitive regex/substring pattern when mode is 'grep'"),
      max_tokens: z
        .number()
        .int()
        .min(500)
        .max(30000)
        .optional()
        .describe("Approximate token cap for returned text (default 8000)"),
    }),
    execute: async (input) => {
      return await provider.withClient(async (client) => {
        const mode = input.mode ?? "full";
        const maxTokens = input.max_tokens ?? 8000;
        const maxChars = maxTokens * CHARS_PER_TOKEN;

        if (mode === "properties") {
          const doc = await client.objects.retrieve(input.id);
          return { document: summarizeDoc(doc, false) };
        }

        const [doc, textRes] = await Promise.all([
          mode === "full" ? client.objects.retrieve(input.id) : Promise.resolve(null),
          client.objects.getObjectText(input.id),
        ]);
        const fullText = String(textRes?.text ?? "");
        const lines = fullText.split("\n");
        const startLine = input.line_range ? Math.max(1, input.line_range.start) : 1;
        const endLine = input.line_range ? Math.min(lines.length, input.line_range.end) : lines.length;
        const slicedLines = lines.slice(startLine - 1, endLine);

        if (mode === "grep") {
          const pat = input.grep_pattern || "";
          if (!pat) return { error: "grep_pattern is required when mode='grep'" };
          let rx: RegExp;
          try {
            rx = new RegExp(pat, "i");
          } catch {
            rx = new RegExp(pat.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i");
          }
          const matches: { line: number; text: string }[] = [];
          let usedChars = 0;
          let truncated = false;
          for (let i = 0; i < slicedLines.length; i++) {
            if (rx.test(slicedLines[i])) {
              const ctxStart = Math.max(0, i - 1);
              const ctxEnd = Math.min(slicedLines.length - 1, i + 1);
              const snippet = slicedLines.slice(ctxStart, ctxEnd + 1).join("\n");
              if (usedChars + snippet.length > maxChars) {
                truncated = true;
                break;
              }
              matches.push({ line: startLine + i, text: snippet });
              usedChars += snippet.length;
            }
          }
          return {
            id: input.id,
            pattern: pat,
            line_count: lines.length,
            matches,
            truncated,
          };
        }

        const joined = slicedLines.join("\n");
        const truncated = joined.length > maxChars;
        const textOut = truncated ? joined.slice(0, maxChars) : joined;
        return {
          ...(doc ? { document: summarizeDoc(doc, false) } : { id: input.id }),
          line_count: lines.length,
          selected_range: { start: startLine, end: endLine },
          truncated,
          text: textOut,
        };
      });
    },
  });

  return {
    vertesia_list_content_types,
    vertesia_get_content_type,
    vertesia_search_documents,
    vertesia_fetch_document,
  };
}
