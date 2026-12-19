#!/usr/bin/env python3
"""Read-only Vertesia Context Layer stdio MCP server for Paper Trail v2.1.

Exposes the exact 4 canonical read-only context-layer tools used in the
Mastra + Vertesia baseline (`scripts/baselines/mastra-pinecone/vertesia_tools.ts`):
  1. list_content_types  - GET  /api/v1/types/catalog
  2. get_content_type    - GET  /api/v1/types/{id}
  3. search_documents    - POST /api/v1/objects/search  or  POST /api/v1/query (DSL/aggs)
  4. fetch_document      - GET  /api/v1/objects/{id}    +   GET  /api/v1/objects/{id}/text

Auth: uses `VERTESIA_API_KEY` if set, otherwise refreshes/reads a bearer token
from `vertesia -p <VERTESIA_PROFILE> auth token` (default profile: `dev1-api`).

Run via Stirrup `mcp.json`:
  {
    "mcpServers": {
      "vertesia": {
        "command": "uv",
        "args": ["run", "--project", "scripts/harnesses/stirrup", "python", "scripts/baselines/vertesia_mcp_server.py"],
        "env": {
          "VERTESIA_URL": "https://api.dev1.vertesia.io",
          "VERTESIA_PROFILE": "dev1-api"
        }
      }
    }
  }
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

SERVER_URL = os.environ.get("VERTESIA_URL", "https://api.dev1.vertesia.io").rstrip("/")
PROFILE = os.environ.get("VERTESIA_PROFILE", "dev1-api")
API_KEY = os.environ.get("VERTESIA_API_KEY", "").strip()
BENCHMARK_CUTOFF_ISO = os.environ.get("VERTESIA_CUTOFF_ISO", "2026-11-25T00:00:00Z")
CHARS_PER_TOKEN = 4


class _VertesiaHTTP:
    def __init__(self) -> None:
        self._token = self._fetch_token()
        self._last_refresh = 0.0
        self._client = httpx.Client(base_url=SERVER_URL, timeout=120.0)

    def _fetch_token(self) -> str:
        if API_KEY:
            return API_KEY
        proc = subprocess.run(
            ["vertesia", "-p", PROFILE, "auth", "token"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        subprocess.run(["vertesia", "-p", PROFILE, "auth", "refresh"], capture_output=True, check=False)
        proc = subprocess.run(
            ["vertesia", "-p", PROFILE, "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.strip()

    def _refresh(self) -> None:
        now = time.monotonic()
        if not API_KEY and now - self._last_refresh > 15.0:
            subprocess.run(["vertesia", "-p", PROFILE, "auth", "refresh"], capture_output=True, check=False)
            self._token = self._fetch_token()
            self._last_refresh = now

    def request(self, method: str, path: str, *, json_body: Any = None) -> Any:
        headers = {"Authorization": f"Bearer {self._token}"}
        resp = self._client.request(method, path, headers=headers, json=json_body)
        if resp.status_code == 401:
            self._refresh()
            headers = {"Authorization": f"Bearer {self._token}"}
            resp = self._client.request(method, path, headers=headers, json=json_body)
        resp.raise_for_status()
        return resp.json()


_http = _VertesiaHTTP()
mcp = FastMCP("vertesia-context-layer")


def _compact_props(props: Any, max_str: int = 300) -> dict[str, Any]:
    if not isinstance(props, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in props.items():
        if v is None:
            continue
        if isinstance(v, str):
            out[k] = v[:max_str] + "…" if len(v) > max_str else v
        elif isinstance(v, list):
            out[k] = [
                (item[:max_str] + "…" if isinstance(item, str) and len(item) > max_str else item)
                for item in v[:15]
            ]
        elif isinstance(v, dict):
            out[k] = _compact_props(v, max_str)
        else:
            out[k] = v
    return out


def _select_fields(source: Any, select: str) -> dict[str, Any]:
    picked: dict[str, Any] = {}
    if not isinstance(source, dict):
        return picked
    for field_path in [f for f in re.split(r"[\s,]+", select) if f]:
        keys = field_path.split(".")
        val: Any = source
        for k in keys:
            val = val.get(k) if isinstance(val, dict) else None
        if val is None and keys[0] == "properties" and isinstance(source.get("properties"), dict):
            val = source["properties"].get(".".join(keys[1:]))
        if val is None:
            continue
        target = picked
        for k in keys[:-1]:
            if not isinstance(target.get(k), dict):
                target[k] = {}
            target = target[k]
        target[keys[-1]] = val
    return picked


def _summarize_doc(item: dict[str, Any], compact: bool = True) -> dict[str, Any]:
    t = item.get("type")
    type_name = t.get("name") if isinstance(t, dict) else t
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "type": type_name,
        "location": item.get("location"),
        "created_at": item.get("created_at"),
        "properties": _compact_props(item.get("properties")) if compact else (item.get("properties") or {}),
    }


def _apply_cutoff(dsl: dict[str, Any]) -> dict[str, Any]:
    if not BENCHMARK_CUTOFF_ISO:
        return dict(dsl)
    out = dict(dsl)
    cutoff = {"range": {"created_at": {"lte": BENCHMARK_CUTOFF_ISO}}}
    orig = out.get("query")
    if not orig:
        out["query"] = {"bool": {"filter": [cutoff]}}
    elif isinstance(orig, dict) and "bool" in orig:
        bool_q = dict(orig["bool"])
        existing = bool_q.get("filter")
        if isinstance(existing, list):
            bool_q["filter"] = [*existing, cutoff]
        elif existing is not None:
            bool_q["filter"] = [existing, cutoff]
        else:
            bool_q["filter"] = [cutoff]
        out["query"] = {**orig, "bool": bool_q}
    else:
        out["query"] = {"bool": {"must": [orig], "filter": [cutoff]}}
    return out


def _is_pre_cutoff(item: dict[str, Any]) -> bool:
    if not BENCHMARK_CUTOFF_ISO or not item.get("created_at"):
        return True
    return str(item["created_at"]) <= BENCHMARK_CUTOFF_ISO


@mcp.tool()
def list_content_types() -> dict[str, Any]:
    """List all auto-extracted document content types in the Vertesia context layer.
    Call this first to learn exact type names and IDs."""
    types = _http.request("GET", "/api/v1/types/catalog") or []
    return {
        "content_types": [
            {"id": t.get("id"), "name": t.get("name"), "description": t.get("description") or ""}
            for t in types
        ]
    }


@mcp.tool()
def get_content_type(id: str) -> dict[str, Any]:
    """Inspect the exact extracted JSON schema (property names, types, enums, descriptions)
    for a document content type by its id. Use these exact names under `properties.<field>`
    in structured DSL queries and aggregations."""
    t = _http.request("GET", f"/api/v1/types/{id}")
    return {
        "id": t.get("id"),
        "name": t.get("name"),
        "description": t.get("description") or "",
        "object_schema": t.get("object_schema"),
    }


@mcp.tool()
def search_documents(
    query: dict[str, Any] | None = None,
    dsl: dict[str, Any] | None = None,
    limit: int = 20,
    offset: int = 0,
    select: str | None = None,
) -> dict[str, Any]:
    """Search the Vertesia context layer in either Search mode (`query`: hybrid vector/full-text/name/type)
    or native Elasticsearch/OpenSearch DSL mode (`dsl`: exact filters on `properties.<field>`, `type.name`,
    `name`, `location`, `text`, and exact `aggs` for counts, sums, terms, date histograms, or cardinality).
    Use `dsl` with `aggs` and `size: 0` for exact counts/totals/breakdowns."""
    if dsl is not None:
        dsl_copy = _apply_cutoff(dsl)
        max_cap = 500 if select else 100
        if isinstance(dsl_copy.get("size"), int) and dsl_copy["size"] > max_cap:
            dsl_copy["size"] = max_cap
        frm = dsl_copy.get("from") if isinstance(dsl_copy.get("from"), int) else 0
        try:
            res = _http.request("POST", "/api/v1/query", json_body={"dsl": dsl_copy})
        except Exception as exc:
            return {
                "mode": "dsl",
                "error": str(exc)[:600],
                "hint": "Check field names via get_content_type. Use .keyword for terms aggs on text fields.",
            }
        hits = []
        for h in res.get("hits") or []:
            src = h.get("source") or {}
            t = src.get("type")
            base: dict[str, Any] = {
                "id": h.get("id"),
                "score": h.get("score"),
                "name": src.get("name"),
                "type": t.get("name") if isinstance(t, dict) else t,
                "location": src.get("location"),
            }
            if select:
                base.update(_select_fields(src, select))
            else:
                base["properties"] = _compact_props(src.get("properties"))
            hits.append(base)
        total = res.get("total") if isinstance(res.get("total"), int) else len(hits)
        has_more = frm + len(hits) < total
        out: dict[str, Any] = {
            "mode": "dsl",
            "total": total,
            "returned": len(hits),
            "from": frm,
            "has_more": has_more,
            "total_statement": f"{total} documents match in total (exact count); {len(hits)} returned from offset {frm}.",
            "hits": hits,
            "aggregations": res.get("aggregations"),
        }
        if has_more:
            out["next_from"] = frm + len(hits)
        return out

    lim = max(1, min(200, int(limit)))
    off = max(0, int(offset))
    payload: dict[str, Any] = {"query": query or {}, "limit": lim + 1, "offset": off}
    if select:
        payload["select"] = select
    try:
        res = _http.request("POST", "/api/v1/objects/search", json_body=payload)
    except Exception as exc:
        return {"mode": "search", "error": str(exc)[:600]}
    clean = [item for item in (res.get("results") or []) if _is_pre_cutoff(item)]
    has_more = len(clean) > lim
    page = [_summarize_doc(item) for item in clean[:lim]]
    out = {
        "mode": "search",
        "count": len(page),
        "offset": off,
        "has_more": has_more,
        "documents": page,
        "facets": res.get("facets"),
    }
    if has_more:
        out["next_offset"] = off + len(page)
    return out


@mcp.tool()
def fetch_document(
    id: str,
    mode: str = "full",
    line_start: int | None = None,
    line_end: int | None = None,
    grep_pattern: str | None = None,
    max_tokens: int = 8000,
) -> dict[str, Any]:
    """Read a single indexed document by its id: extracted structured properties and/or full text.
    `mode`: 'full' (properties + text, default), 'properties', 'content', or 'grep' (matching lines)."""
    max_chars = max(500, min(30000, int(max_tokens))) * CHARS_PER_TOKEN
    if mode == "properties":
        doc = _http.request("GET", f"/api/v1/objects/{id}")
        return {"document": _summarize_doc(doc, compact=False)}

    doc = _http.request("GET", f"/api/v1/objects/{id}") if mode == "full" else None
    text_res = _http.request("GET", f"/api/v1/objects/{id}/text")
    full_text = str(text_res.get("text") or "") if isinstance(text_res, dict) else str(text_res or "")
    lines = full_text.split("\n")
    s_line = max(1, int(line_start)) if line_start is not None else 1
    e_line = min(len(lines), int(line_end)) if line_end is not None else len(lines)
    sliced = lines[s_line - 1 : e_line]

    if mode == "grep":
        if not grep_pattern:
            return {"error": "grep_pattern is required when mode='grep'"}
        try:
            rx = re.compile(grep_pattern, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(grep_pattern), re.IGNORECASE)
        matches = []
        used = 0
        truncated = False
        for i, line in enumerate(sliced):
            if rx.search(line):
                snippet = "\n".join(sliced[max(0, i - 1) : min(len(sliced), i + 2)])
                if used + len(snippet) > max_chars:
                    truncated = True
                    break
                matches.append({"line": s_line + i, "text": snippet})
                used += len(snippet)
        return {
            "id": id,
            "pattern": grep_pattern,
            "line_count": len(lines),
            "matches": matches,
            "truncated": truncated,
        }

    joined = "\n".join(sliced)
    truncated = len(joined) > max_chars
    out: dict[str, Any] = {
        "line_count": len(lines),
        "selected_range": {"start": s_line, "end": e_line},
        "truncated": truncated,
        "text": joined[:max_chars] if truncated else joined,
    }
    if doc is not None:
        out["document"] = _summarize_doc(doc, compact=False)
    else:
        out["id"] = id
    return out


if __name__ == "__main__":
    mcp.run(transport="stdio")
