#!/usr/bin/env python3
"""Optional neutral Stirrup + MCP reference harness for Paper Trail v2.1.

Lets any team with an MCP-accessible content/context layer (or any LLM provider)
run Paper Trail v2.1 without building an agent loop from scratch, while delegating
batch orchestration, checkpointing, timeouts, and Reliability-30 trials to
`scripts/run_custom.py`.

Note: Holding the harness fixed on Stirrup isolates the content/context layer
and/or model; it does not benchmark a custom agent harness. Teams benchmarking
their own harness should plug directly into `scripts/run_custom.py`.

Subcommands:
    list-tools   Connect to mcp.json and print exposed/blocked MCP tools.
    worker       Single-question stdin/stdout worker for `scripts/run_custom.py --command`.
    run          Run open, held-out, full 150, or reliability-30 via `scripts/run_custom.py`.
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import fnmatch
import importlib.metadata
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote

from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
RUN_CUSTOM = ROOT / "scripts" / "run_custom.py"
DEFAULT_DOCUMENTS = ROOT / "docs" / "data" / "documents.json"
REFERENCE_DATE = "23 November 2026"

ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
S3_URI_RE = re.compile(r"^s3://[^/]+/")


def load_dotenv_file(path: Path) -> None:
    """Load KEY=VALUE pairs from a .env file without overriding existing env vars."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def expand_env_vars(obj: Any) -> Any:
    """Recursively expand ${VAR} and ${VAR:-default} in parsed JSON values."""
    if isinstance(obj, str):
        def _replace(match: re.Match[str]) -> str:
            var, default = match.group(1), match.group(2)
            if var in os.environ:
                return os.environ[var]
            if default is not None:
                return default
            raise ValueError(
                f"Environment variable '{var}' referenced in MCP config is not set."
            )

        return ENV_VAR_RE.sub(_replace, obj)
    if isinstance(obj, list):
        return [expand_env_vars(item) for item in obj]
    if isinstance(obj, dict):
        return {k: expand_env_vars(v) for k, v in obj.items()}
    return obj


def load_mcp_config_dict(config_path: Path) -> dict[str, Any]:
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    return expand_env_vars(raw)


def refresh_oauth_token_if_needed(
    token_file: Path,
    *,
    env_var: str,
    token_url: str | None = None,
    skew_seconds: int = 300,
) -> None:
    """Load an OAuth 2.0 token JSON file into `os.environ[env_var]`, refreshing
    under an exclusive file lock if within `skew_seconds` of expiry."""
    lock_path = token_file.with_suffix(token_file.suffix + ".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            tok = json.loads(token_file.read_text(encoding="utf-8"))
            obtained = float(tok.get("obtained_at") or 0)
            expires_in = float(tok.get("expires_in") or 3600)
            needs_refresh = (time.time() - obtained) >= max(60.0, expires_in - skew_seconds)
            url = token_url or tok.get("token_url")
            if needs_refresh and tok.get("refresh_token") and tok.get("client_id") and url:
                body = urllib.parse.urlencode(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": tok["refresh_token"],
                        "client_id": tok["client_id"],
                    }
                ).encode("utf-8")
                req = urllib.request.Request(url, data=body, method="POST")
                with urllib.request.urlopen(req, timeout=20) as resp:
                    nt = json.loads(resp.read().decode("utf-8"))
                nt["client_id"] = tok["client_id"]
                nt["token_url"] = url
                nt.setdefault("refresh_token", tok["refresh_token"])
                nt["obtained_at"] = int(time.time())
                tmp = token_file.with_suffix(token_file.suffix + ".tmp")
                tmp.write_text(json.dumps(nt, indent=2), encoding="utf-8")
                os.chmod(tmp, 0o600)
                os.replace(tmp, token_file)
                tok = nt
            access = tok.get("access_token")
            if not access:
                raise ValueError(f"No access_token found in {token_file}")
            os.environ[env_var] = str(access)
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)


def parse_csv_patterns(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def tool_matches_patterns(tool_name: str, patterns: list[str]) -> bool:
    """Match a Stirrup MCP tool name ('server__tool') or unprefixed 'tool' against globs."""
    candidates = [tool_name.lower()]
    if "__" in tool_name:
        candidates.append(tool_name.split("__", 1)[1].lower())
    for pat in patterns:
        pat_l = pat.lower()
        if any(fnmatch.fnmatchcase(cand, pat_l) for cand in candidates):
            return True
    return False


def build_system_prompt(
    extra_instructions: str | None = None,
    *,
    has_mcp: bool = True,
    code_exec: bool = True,
    library_dir: Path | None = None,
) -> str:
    if has_mcp and library_dir is not None:
        source_desc = (
            f"a 9,832-document NASA library accessed through the connected read-only MCP tools "
            f"and the read-only raw library folder at `{library_dir}`"
        )
    elif library_dir is not None:
        source_desc = (
            f"a 9,832-document NASA library stored read-only at `{library_dir}` "
            "(do NOT modify or create files inside the library directory)"
        )
    else:
        source_desc = (
            "a 9,832-document NASA library accessed exclusively through the connected read-only MCP tools"
        )

    rules = [
        f"1. Answer ONLY from evidence retrieved from the library. Do NOT use outside knowledge, general memory, or web search.",
        "2. Search thoroughly — issue multiple targeted queries, reads, or aggregations when counting, listing, reconciling across folders, or verifying clauses, numbers, and dates.",
    ]
    if code_exec:
        if library_dir is not None:
            rules.append(
                "3. You have a local `code_exec` shell/Python sandbox in a fresh temporary scratchpad directory. "
                f"Use it for inspecting `{library_dir}` (read-only) and for Python calculations, counting, sorting, "
                "and table reconciliation. Do NOT access the network or internet."
            )
        else:
            rules.append(
                "3. You have a local `code_exec` shell/Python scratchpad (and `view_image` to visually inspect "
                "rendered PNG/image files saved in your scratchpad, e.g. via `pdftoppm` on downloaded PDFs) in a "
                "fresh empty temp directory for calculations, counting, sorting, date arithmetic, and reconciling "
                "data retrieved from MCP. Do NOT browse the web or read local files outside your scratchpad."
            )
    rules.append(
        f"{len(rules) + 1}. When ready, call the `finish` tool and put your COMPLETE, self-contained final answer "
        "in the `answer` field (it is graded directly; do not write 'see above')."
    )
    rules.append(
        f"{len(rules) + 1}. Include the exact relative library paths of the documents you relied on in `sources` "
        "(e.g., `Agreements/Active/HQ/...pdf`)."
    )
    rules.append(
        f"{len(rules) + 1}. If after thorough searching the answer cannot be found in the library, clearly state "
        "that rather than guessing."
    )

    prompt = (
        f"Treat today as {REFERENCE_DATE}. "
        f"You are answering an enterprise document benchmark question strictly from {source_desc}.\n"
        "Rules:\n" + "\n".join(rules)
    )
    if extra_instructions:
        prompt += f"\n\nAdditional backend guidance:\n{extra_instructions.strip()}"
    return prompt


def load_valid_document_paths(documents_path: Path = DEFAULT_DOCUMENTS) -> set[str]:
    if not documents_path.is_file():
        return set()
    docs = json.loads(documents_path.read_text(encoding="utf-8"))
    return {d["path"] for d in docs if isinstance(d, dict) and isinstance(d.get("path"), str)}


def normalize_candidate_path(raw: str) -> str:
    s = unquote(raw.strip().strip("`\"'"))
    s = S3_URI_RE.sub("", s)
    for prefix in ("./", "/", "library/"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s


def extract_sources(
    raw_sources: list[str] | None,
    answer_text: str,
    valid_paths: set[str],
) -> list[str]:
    """Normalize cited library paths and validate against documents.json when available."""
    seen: set[str] = set()
    out: list[str] = []

    for item in raw_sources or []:
        if not isinstance(item, str) or not item.strip():
            continue
        cleaned = normalize_candidate_path(item)
        if not cleaned:
            continue
        if valid_paths and cleaned not in valid_paths:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)

    if not out and valid_paths and answer_text:
        # Preserve mention order if the model cited exact paths in prose rather than `sources`.
        matches: list[tuple[int, str]] = []
        for path in valid_paths:
            idx = answer_text.find(path)
            if idx != -1:
                matches.append((idx, path))
        for _, path in sorted(matches):
            if path not in seen:
                seen.add(path)
                out.append(path)

    return out


class PaperTrailFinishParams(BaseModel):
    """Final Paper Trail benchmark response."""

    answer: Annotated[
        str,
        Field(
            description=(
                "Your COMPLETE, self-contained final answer to the benchmark question, "
                "grounded strictly in retrieved library evidence. Graded directly."
            )
        ),
    ]
    sources: Annotated[
        list[str],
        Field(
            default_factory=list,
            description=(
                "Exact relative library paths of documents relied upon "
                "(e.g. 'Agreements/Active/HQ/example.pdf'). Leave empty if none."
            ),
        ),
    ]


def _make_stirrup_components():
    """Import Stirrup lazily so CLI parsing and helpers stay fast and clean."""
    from json_schema_to_pydantic import create_model as j2p_create_model
    from stirrup import Agent, AssistantMessage, Tool, ToolProvider, ToolResult, ToolUseCountMetadata, joined_text
    from stirrup.clients.chat_completions_client import ChatCompletionsClient
    from stirrup.clients.litellm_client import LiteLLMClient
    from stirrup.clients.open_responses_client import OpenResponsesClient
    from stirrup.constants import DEFAULT_FINISH_TOOL_NAME
    from stirrup.tools import LocalCodeExecToolProvider, ViewImageToolProvider
    from stirrup.tools.mcp import MCPConfig, MCPToolProvider
    from stirrup.utils.logging import AgentLoggerBase

    async def _finish_executor(params: PaperTrailFinishParams) -> ToolResult[ToolUseCountMetadata]:
        return ToolResult(content="Final answer recorded.", metadata=ToolUseCountMetadata(), success=True)

    finish_tool = Tool[PaperTrailFinishParams, ToolUseCountMetadata](
        name=DEFAULT_FINISH_TOOL_NAME,
        description=(
            "Submit your final answer to the Paper Trail question and finish the task. "
            "Put your complete final answer in `answer` and cited library paths in `sources`."
        ),
        parameters=PaperTrailFinishParams,
        executor=_finish_executor,
    )

    class QuietStderrLogger(AgentLoggerBase):
        """Minimal logger that writes only to stderr (never corrupting stdout JSON)."""

        def __init__(self, verbose: bool = False) -> None:
            self.verbose = verbose
            self.name = ""
            self.model = None
            self.max_turns = None
            self.depth = 0
            self.finish_params = None
            self.run_metadata = None
            self.output_dir = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb) -> None:
            return None

        def _log(self, level: str, msg: str, *args: object) -> None:
            if not self.verbose and level in ("DEBUG", "INFO"):
                return
            formatted = msg % args if args else msg
            print(f"[stirrup {level}] {formatted}", file=sys.stderr, flush=True)

        def on_step(self, step: int, tool_calls: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> None:
            if self.verbose:
                print(
                    f"[stirrup] step={step} tool_calls={tool_calls} "
                    f"in={input_tokens} out={output_tokens}",
                    file=sys.stderr,
                    flush=True,
                )

        def assistant_message(self, turn: int, max_turns: int, assistant_message) -> None:
            if self.verbose:
                print(f"[stirrup] turn {turn}/{max_turns}", file=sys.stderr, flush=True)

        def user_message(self, user_message) -> None:
            pass

        def task_message(self, task) -> None:
            pass

        def tool_result(self, tool_message) -> None:
            if self.verbose:
                status = "ok" if tool_message.success else "err"
                print(f"[stirrup] tool {tool_message.name} -> {status}", file=sys.stderr, flush=True)

        def context_summarization_start(self, pct_used: float, cutoff: float) -> None:
            self._log("INFO", "context summarization start (%.0f%% >= %.0f%%)", pct_used * 100, cutoff * 100)

        def context_summarization_complete(self, summary: str, bridge: str) -> None:
            self._log("INFO", "context summarization complete")

        def debug(self, message: str, *args: object) -> None:
            self._log("DEBUG", message, *args)

        def info(self, message: str, *args: object) -> None:
            self._log("INFO", message, *args)

        def warning(self, message: str, *args: object) -> None:
            self._log("WARN", message, *args)

        def error(self, message: str, *args: object) -> None:
            self._log("ERROR", message, *args)

    class FilteredMCPToolProvider(MCPToolProvider):
        """Subclass Stirrup's MCPToolProvider with read-only allow/disallow filtering and
        permissive JSON-schema conversion for real-world MCP servers."""

        def __init__(
            self,
            config: MCPConfig,
            server_names: list[str] | None = None,
            allow_patterns: list[str] | None = None,
            disallow_patterns: list[str] | None = None,
        ) -> None:
            super().__init__(config=config, server_names=server_names)
            self._allow = allow_patterns or []
            self._disallow = disallow_patterns or []
            self.exposed_tools: list[str] = []
            self.blocked_tools: list[str] = []

        def get_all_tools(self) -> list[Tool[Any, ToolUseCountMetadata]]:
            tools: list[Tool[Any, ToolUseCountMetadata]] = []
            self.exposed_tools = []
            self.blocked_tools = []
            discovered = 0

            for server_name, server_tools in self._tools.items():
                for tool_info in server_tools:
                    discovered += 1
                    mcp_tool_name = tool_info["name"]
                    unique_name = f"{server_name}__{mcp_tool_name}"

                    if self._allow and not tool_matches_patterns(unique_name, self._allow):
                        self.blocked_tools.append(unique_name)
                        continue
                    if self._disallow and tool_matches_patterns(unique_name, self._disallow):
                        self.blocked_tools.append(unique_name)
                        continue

                    raw_schema = tool_info.get("schema") or {"type": "object", "properties": {}}
                    params_model = j2p_create_model(
                        raw_schema,
                        allow_undefined_type=True,
                        allow_undefined_array_items=True,
                    )

                    async def executor(
                        params: BaseModel,
                        _server: str = server_name,
                        _tool: str = mcp_tool_name,
                    ) -> ToolResult[ToolUseCountMetadata]:
                        content = await self.call_tool(_server, _tool, params.model_dump(exclude_none=True))
                        return ToolResult(content=content, metadata=ToolUseCountMetadata())

                    tools.append(
                        Tool(
                            name=unique_name,
                            description=tool_info.get("description") or f"Tool '{mcp_tool_name}' from {server_name}",
                            parameters=params_model,
                            executor=executor,
                        )
                    )
                    self.exposed_tools.append(unique_name)

            if not tools:
                raise RuntimeError(
                    "No MCP tools remained after filtering "
                    f"(discovered={discovered}, blocked={self.blocked_tools})."
                )
            return tools

    return {
        "Agent": Agent,
        "AssistantMessage": AssistantMessage,
        "joined_text": joined_text,
        "ChatCompletionsClient": ChatCompletionsClient,
        "LiteLLMClient": LiteLLMClient,
        "OpenResponsesClient": OpenResponsesClient,
        "MCPConfig": MCPConfig,
        "LocalCodeExecToolProvider": LocalCodeExecToolProvider,
        "ViewImageToolProvider": ViewImageToolProvider,
        "finish_tool": finish_tool,
        "QuietStderrLogger": QuietStderrLogger,
        "FilteredMCPToolProvider": FilteredMCPToolProvider,
    }


def _extract_cached_tokens_from_usage(usage: Any) -> int:
    """Extract cached input token count from LiteLLM / OpenAI / Anthropic / Gemini usage objects."""
    if usage is None:
        return 0
    if isinstance(usage, dict):
        details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
        if isinstance(details, dict) and details.get("cached_tokens"):
            return int(details["cached_tokens"])
        if usage.get("cache_read_input_tokens"):
            return int(usage["cache_read_input_tokens"])
        return 0
    details = getattr(usage, "prompt_tokens_details", None) or getattr(usage, "input_tokens_details", None)
    if details is not None:
        val = details.get("cached_tokens") if isinstance(details, dict) else getattr(details, "cached_tokens", None)
        if val:
            return int(val)
    val = getattr(usage, "cache_read_input_tokens", None)
    return int(val) if val else 0


def build_llm_client(
    components: dict[str, Any],
    *,
    client_kind: str,
    model: str,
    effort: str | None,
    max_tokens: int,
    context_window: int,
    base_url: str | None,
    api_key_env: str | None,
    prompt_cache: bool = True,
) -> Any:
    reasoning_effort = None if (not effort or effort.lower() == "none") else effort
    api_key = os.environ.get(api_key_env) if api_key_env else None
    if api_key_env and not api_key:
        raise ValueError(f"--api-key-env {api_key_env!r} was specified, but that env var is unset.")

    if client_kind == "litellm":
        import stirrup.clients.litellm_client as lc_mod

        extra_kwargs: dict[str, Any] = {}
        if prompt_cache and ("anthropic" in model.lower() or "claude" in model.lower()):
            # Enable Anthropic prompt caching breakpoints via LiteLLM
            extra_kwargs["cache_control_injection_points"] = [
                {"location": "message", "role": "system"},
                {"location": "message", "index": -1},
            ]

        client = components["LiteLLMClient"](
            model_slug=model,
            max_tokens=max_tokens,
            context_window_tokens=context_window,
            reasoning_effort=reasoning_effort,
            api_key=api_key,
            kwargs=extra_kwargs or None,
        )
        client._pt_cached_input_tokens = 0
        orig_acompletion = lc_mod.acompletion

        async def _tracked_acompletion(*a: Any, **kw: Any) -> Any:
            resp = await orig_acompletion(*a, **kw)
            usage = resp.get("usage") if isinstance(resp, dict) else getattr(resp, "usage", None)
            client._pt_cached_input_tokens += _extract_cached_tokens_from_usage(usage)
            return resp

        lc_mod.acompletion = _tracked_acompletion
        return client
    if client_kind == "chat-completions":
        client = components["ChatCompletionsClient"](
            model=model,
            max_tokens=max_tokens,
            context_window_tokens=context_window,
            base_url=base_url,
            api_key=api_key,
            reasoning_effort=reasoning_effort,
        )
        client._pt_cached_input_tokens = 0
        orig_create = client._client.chat.completions.create

        async def _tracked_create(*a: Any, **kw: Any) -> Any:
            resp = await orig_create(*a, **kw)
            client._pt_cached_input_tokens += _extract_cached_tokens_from_usage(getattr(resp, "usage", None))
            return resp

        client._client.chat.completions.create = _tracked_create
        return client
    if client_kind == "open-responses":
        client = components["OpenResponsesClient"](
            model=model,
            max_tokens=max_tokens,
            context_window_tokens=context_window,
            base_url=base_url,
            api_key=api_key,
            reasoning_effort=reasoning_effort,
        )
        client._pt_cached_input_tokens = 0
        orig_create = client._client.responses.create

        async def _tracked_resp_create(*a: Any, **kw: Any) -> Any:
            resp = await orig_create(*a, **kw)
            client._pt_cached_input_tokens += _extract_cached_tokens_from_usage(getattr(resp, "usage", None))
            return resp

        client._client.responses.create = _tracked_resp_create
        return client
    raise ValueError(f"Unsupported --client {client_kind!r}")


def extract_token_usage(metadata: Any) -> tuple[int | None, int | None, int | None]:
    """Sum Stirrup TokenUsage entries (single object or list) into (input, output, reasoning)."""
    if not isinstance(metadata, dict):
        return None, None, None
    raw = metadata.get("token_usage")
    if raw is None:
        return None, None, None
    items = raw if isinstance(raw, list) else [raw]
    if not items:
        return None, None, None
    total_in = 0
    total_out = 0
    total_reason = 0
    found = False
    for item in items:
        if hasattr(item, "input") and hasattr(item, "output"):
            total_in += int(item.input)
            total_out += int(item.output)
            total_reason += int(getattr(item, "reasoning", 0) or 0)
            found = True
        elif isinstance(item, dict) and "input" in item:
            total_in += int(item.get("input") or 0)
            r = int(item.get("reasoning") or 0)
            total_out += int(item.get("answer") or 0) + r
            total_reason += r
            found = True
    return (total_in, total_out, total_reason) if found else (None, None, None)


def fallback_answer_from_history(message_history: list[list[Any]], assistant_cls: type, joined_text_fn) -> str:
    """If max_turns was reached without calling finish, recover the last assistant text."""
    for group in reversed(message_history):
        for msg in reversed(group):
            if isinstance(msg, assistant_cls):
                text = (joined_text_fn(msg) or "").strip()
                if text:
                    return text
    return ""


async def answer_question_async(
    question: dict[str, Any],
    *,
    mcp_config_path: Path | None,
    servers: list[str] | None,
    allow_patterns: list[str],
    disallow_patterns: list[str],
    client: Any,
    components: dict[str, Any],
    max_turns: int,
    context_summarization_cutoff: float,
    code_exec: bool = True,
    shell_timeout: int = 180,
    library_dir: Path | None = None,
    extra_instructions: str | None = None,
    documents_path: Path = DEFAULT_DOCUMENTS,
    verbose: bool = False,
) -> dict[str, Any]:
    tools: list[Any] = []
    if mcp_config_path is not None:
        config_dict = load_mcp_config_dict(mcp_config_path)
        mcp_config = components["MCPConfig"].model_validate(config_dict)
        tools.append(
            components["FilteredMCPToolProvider"](
                config=mcp_config,
                server_names=servers,
                allow_patterns=allow_patterns,
                disallow_patterns=disallow_patterns,
            )
        )
    if code_exec or library_dir is not None:
        desc = (
            "Run shell or Python commands in a fresh isolated scratchpad directory for local "
            "calculations, counting, sorting, and reconciliation (NO network/internet access)."
            if library_dir is None
            else (
                f"Run shell or Python commands in a fresh scratchpad to inspect the read-only NASA library "
                f"at {library_dir} (pdftotext, rg, python3, etc.) and perform local calculations. "
                "Do NOT modify the library or access the network."
            )
        )
        exec_env = components["LocalCodeExecToolProvider"](
            shell_timeout=shell_timeout,
            description=desc,
        )
        tools.append(exec_env)
        tools.append(components["ViewImageToolProvider"](exec_env))
    if not tools:
        raise ValueError("Provide --mcp-config and/or --library-dir.")

    agent = components["Agent"](
        client=client,
        name="paper-trail-stirrup",
        max_turns=max_turns,
        system_prompt=build_system_prompt(
            extra_instructions,
            has_mcp=mcp_config_path is not None,
            code_exec=code_exec or (library_dir is not None),
            library_dir=library_dir,
        ),
        tools=tools,
        finish_tool=components["finish_tool"],
        context_summarization_cutoff=context_summarization_cutoff,
        logger=components["QuietStderrLogger"](verbose=verbose),
    )

    prompt = question.get("prompt") or f"Treat today as {REFERENCE_DATE}. {question['question']}"

    async with agent.session(clear_cache_on_success=True, cache_on_interrupt=False) as session:
        finish_params, history, metadata = await session.run(prompt)

    answer_text = ""
    raw_sources: list[str] = []
    if finish_params is not None:
        answer_text = (getattr(finish_params, "answer", "") or "").strip()
        raw_sources = list(getattr(finish_params, "sources", []) or [])

    if not answer_text:
        answer_text = fallback_answer_from_history(
            history, components["AssistantMessage"], components["joined_text"]
        )

    valid_paths = load_valid_document_paths(documents_path)
    sources = extract_sources(raw_sources, answer_text, valid_paths)

    input_tokens, output_tokens, reasoning_tokens = extract_token_usage(metadata)
    cached_input_tokens = getattr(client, "_pt_cached_input_tokens", None)
    assistant_cls = components["AssistantMessage"]
    llm_calls = sum(1 for group in history for msg in group if isinstance(msg, assistant_cls))
    tool_calls = sum(
        len(v)
        for k, v in (metadata.items() if isinstance(metadata, dict) else [])
        if not k.startswith("_") and k != "token_usage" and isinstance(v, list)
    )

    out: dict[str, Any] = {
        "answer": answer_text,
        "sources": sources,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "llm_calls": llm_calls,
        "tool_calls": tool_calls,
    }
    if cached_input_tokens is not None:
        out["cached_input_tokens"] = int(cached_input_tokens)
    if reasoning_tokens is not None:
        out["reasoning_tokens"] = int(reasoning_tokens)
    return out


async def list_tools_async(
    mcp_config_path: Path,
    servers: list[str] | None,
    allow_patterns: list[str],
    disallow_patterns: list[str],
) -> tuple[list[str], list[str]]:
    components = _make_stirrup_components()
    config_dict = load_mcp_config_dict(mcp_config_path)
    mcp_config = components["MCPConfig"].model_validate(config_dict)
    provider = components["FilteredMCPToolProvider"](
        config=mcp_config,
        server_names=servers,
        allow_patterns=allow_patterns,
        disallow_patterns=disallow_patterns,
    )
    async with provider:
        return list(provider.exposed_tools), list(provider.blocked_tools)


def add_harness_args(ap: argparse.ArgumentParser, *, require_model: bool) -> None:
    ap.add_argument("--mcp-config", help="Path to mcp.json (supports ${ENV_VAR} expansion; required unless --library-dir is set)")
    ap.add_argument("--library-dir", help="Optional read-only path to raw ./library folder (enables local code_exec)")
    ap.add_argument(
        "--code-exec",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable isolated local Python/shell scratchpad (`code_exec`, default: on; use --no-code-exec for pure MCP-only)",
    )
    ap.add_argument("--shell-timeout", type=int, default=180, help="Per-command timeout in seconds for code_exec (default: 180)")
    ap.add_argument("--servers", help="Comma-separated server names from mcp.json (default: all)")
    ap.add_argument("--allow-tools", help="Comma-separated glob allowlist for MCP tools (matches server__tool or tool)")
    ap.add_argument(
        "--disallow-tools",
        help="Comma-separated glob denylist for MCP tools (e.g. '*write*,*delete*,*create*,*update*')",
    )
    ap.add_argument(
        "--client",
        choices=["litellm", "chat-completions", "open-responses"],
        default="litellm",
        help="Stirrup LLM client backend (default: litellm)",
    )
    ap.add_argument(
        "--model",
        required=require_model,
        help="Model identifier (e.g. anthropic/claude-opus-5-5, openai/gpt-6.2-sol, gemini/gemini-4-neon)",
    )
    ap.add_argument(
        "--effort",
        default="medium",
        help="Reasoning effort: low, medium, high, or none (default: medium, Paper Trail standard)",
    )
    ap.add_argument("--max-tokens", type=int, default=16384, help="Max output tokens per LLM turn (default: 16384)")
    ap.add_argument(
        "--context-window",
        type=int,
        default=200000,
        help="Model context window tokens for Stirrup auto-summarization (default: 200000)",
    )
    ap.add_argument(
        "--summarization-cutoff",
        type=float,
        default=0.7,
        help="Fraction of context window that triggers Stirrup history compaction (default: 0.7)",
    )
    ap.add_argument("--max-turns", type=int, default=40, help="Max agent turns per question (default: 40)")
    ap.add_argument("--base-url", help="Custom API base URL (for chat-completions or open-responses)")
    ap.add_argument("--api-key-env", help="Env var holding the LLM API key (optional; LiteLLM uses provider defaults)")
    ap.add_argument("--oauth-token-file", help="Optional OAuth 2.0 token JSON file to auto-refresh before each question")
    ap.add_argument("--oauth-token-env", help="Env var name to populate from --oauth-token-file (e.g. VERTESIA_MCP_TOKEN)")
    ap.add_argument("--oauth-token-url", help="Optional OAuth 2.0 token endpoint URL (if not stored in token JSON)")
    ap.add_argument(
        "--prompt-cache",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable Anthropic prompt-cache breakpoints via LiteLLM and track cached_input_tokens (default: on)",
    )
    ap.add_argument("--extra-instructions", help="Optional backend-specific read-only usage hint appended to system prompt")
    ap.add_argument("--verbose", action="store_true", help="Print per-turn Stirrup progress to stderr")


def installed_stirrup_version() -> str:
    try:
        return importlib.metadata.version("stirrup")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def cmd_list_tools(args: argparse.Namespace) -> int:
    exposed, blocked = asyncio.run(
        list_tools_async(
            Path(args.mcp_config).resolve(),
            parse_csv_patterns(args.servers) or None,
            parse_csv_patterns(args.allow_tools),
            parse_csv_patterns(args.disallow_tools),
        )
    )
    print(f"Exposed MCP tools ({len(exposed)}):")
    for name in exposed:
        print(f"  + {name}")
    if blocked:
        print(f"Blocked MCP tools ({len(blocked)}):")
        for name in blocked:
            print(f"  - {name}")
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    if not args.mcp_config and not args.library_dir:
        raise SystemExit("Either --mcp-config or --library-dir must be provided.")
    real_stdout = sys.stdout
    sys.stdout = sys.stderr  # keep any library/MCP chatter strictly off stdout
    if args.oauth_token_file:
        if not args.oauth_token_env:
            raise SystemExit("--oauth-token-env is required when --oauth-token-file is set.")
        refresh_oauth_token_if_needed(
            Path(args.oauth_token_file).resolve(),
            env_var=args.oauth_token_env,
            token_url=args.oauth_token_url,
        )
    question = json.load(sys.stdin)
    components = _make_stirrup_components()
    client = build_llm_client(
        components,
        client_kind=args.client,
        model=args.model,
        effort=args.effort,
        max_tokens=args.max_tokens,
        context_window=args.context_window,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
        prompt_cache=args.prompt_cache,
    )
    result = asyncio.run(
        answer_question_async(
            question,
            mcp_config_path=Path(args.mcp_config).resolve() if args.mcp_config else None,
            servers=parse_csv_patterns(args.servers) or None,
            allow_patterns=parse_csv_patterns(args.allow_tools),
            disallow_patterns=parse_csv_patterns(args.disallow_tools),
            client=client,
            components=components,
            max_turns=args.max_turns,
            context_summarization_cutoff=args.summarization_cutoff,
            code_exec=args.code_exec,
            shell_timeout=args.shell_timeout,
            library_dir=Path(args.library_dir).resolve() if args.library_dir else None,
            extra_instructions=args.extra_instructions,
            verbose=args.verbose,
        )
    )
    json.dump(result, real_stdout, ensure_ascii=False)
    real_stdout.write("\n")
    real_stdout.flush()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if not args.mcp_config and not args.library_dir:
        raise SystemExit("Either --mcp-config or --library-dir must be provided.")
    worker_argv = [
        sys.executable,
        str(Path(__file__).resolve()),
        "worker",
        "--client",
        args.client,
        "--model",
        args.model,
        "--effort",
        args.effort,
        "--max-tokens",
        str(args.max_tokens),
        "--context-window",
        str(args.context_window),
        "--summarization-cutoff",
        str(args.summarization_cutoff),
        "--max-turns",
        str(args.max_turns),
        "--shell-timeout",
        str(args.shell_timeout),
        "--code-exec" if args.code_exec else "--no-code-exec",
        "--prompt-cache" if args.prompt_cache else "--no-prompt-cache",
    ]
    if args.mcp_config:
        worker_argv += ["--mcp-config", str(Path(args.mcp_config).resolve())]
    if args.library_dir:
        worker_argv += ["--library-dir", str(Path(args.library_dir).resolve())]
    if args.servers:
        worker_argv += ["--servers", args.servers]
    if args.allow_tools:
        worker_argv += ["--allow-tools", args.allow_tools]
    if args.disallow_tools:
        worker_argv += ["--disallow-tools", args.disallow_tools]
    if args.base_url:
        worker_argv += ["--base-url", args.base_url]
    if args.api_key_env:
        worker_argv += ["--api-key-env", args.api_key_env]
    if args.oauth_token_file:
        worker_argv += ["--oauth-token-file", str(Path(args.oauth_token_file).resolve())]
    if args.oauth_token_env:
        worker_argv += ["--oauth-token-env", args.oauth_token_env]
    if args.oauth_token_url:
        worker_argv += ["--oauth-token-url", args.oauth_token_url]
    if args.extra_instructions:
        worker_argv += ["--extra-instructions", args.extra_instructions]
    if args.verbose:
        worker_argv.append("--verbose")

    system_meta: dict[str, Any] = {}
    if args.system:
        system_meta = json.loads(Path(args.system).read_text(encoding="utf-8"))
    system_meta.setdefault("harness", "Stirrup")
    system_meta["harness_version"] = system_meta.get("harness_version") or installed_stirrup_version()
    if not system_meta.get("model") or str(system_meta["model"]).startswith("Exact model"):
        system_meta["model"] = args.model
    if not system_meta.get("reasoning_effort") or str(system_meta["reasoning_effort"]).startswith("Effort"):
        system_meta["reasoning_effort"] = "" if args.effort.lower() == "none" else args.effort

    tmp_sys_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tmp:
            json.dump(system_meta, tmp, indent=2, ensure_ascii=False)
            tmp_sys_path = tmp.name

        runner_argv = [
            sys.executable,
            str(RUN_CUSTOM),
            "--system-id",
            args.system_id,
            "--command",
            shlex.join(worker_argv),
            "--system",
            tmp_sys_path,
            "--workers",
            str(args.workers),
            "--time-limit",
            str(args.time_limit),
            "--trials",
            str(args.trials),
        ]
        if args.split:
            runner_argv += ["--split", args.split]
        if args.ids:
            runner_argv += ["--ids", args.ids]
        if args.suite:
            runner_argv += ["--suite", args.suite]
        if args.out_dir:
            runner_argv += ["--out-dir", args.out_dir]

        return subprocess.run(runner_argv, check=False).returncode
    finally:
        if tmp_sys_path and os.path.exists(tmp_sys_path):
            os.unlink(tmp_sys_path)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="subcommand", required=True)

    p_list = sub.add_parser("list-tools", help="Connect to mcp.json and print exposed/blocked MCP tools")
    p_list.add_argument("--mcp-config", required=True, help="Path to mcp.json")
    p_list.add_argument("--servers", help="Comma-separated server names from mcp.json (default: all)")
    p_list.add_argument("--allow-tools", help="Comma-separated glob allowlist for MCP tools")
    p_list.add_argument("--disallow-tools", help="Comma-separated glob denylist for MCP tools")

    p_worker = sub.add_parser("worker", help="Single-question stdin/stdout worker for run_custom.py --command")
    add_harness_args(p_worker, require_model=True)

    p_run = sub.add_parser("run", help="Run Paper Trail questions via scripts/run_custom.py")
    p_run.add_argument("--system-id", required=True, help="Output file stem: <out-dir>/<system-id>.json")
    p_run.add_argument("--system", help="Path to system metadata JSON (see system.example.json)")
    p_run.add_argument("--suite", choices=["reliability-30"], help="Run frozen Reliability-30 subset")
    p_run.add_argument("--split", choices=["open", "held-out"], help="Run one split only ('open' = 25 questions)")
    p_run.add_argument("--ids", help="Comma-separated question IDs, e.g. P6,P7,P15")
    p_run.add_argument("--trials", type=int, default=1, help="Independent trials per question (default: 1)")
    p_run.add_argument("--workers", type=int, default=4, help="Parallel questions to run (default: 4)")
    p_run.add_argument("--time-limit", type=int, default=3600, help="Seconds per question (benchmark rule: 3600)")
    p_run.add_argument("--out-dir", help="Output directory (default: ./runs)")
    add_harness_args(p_run, require_model=True)

    return ap


def main(argv: list[str] | None = None) -> int:
    load_dotenv_file(ROOT / ".env")
    args = build_parser().parse_args(argv)
    if args.subcommand == "list-tools":
        return cmd_list_tools(args)
    if args.subcommand == "worker":
        return cmd_worker(args)
    if args.subcommand == "run":
        return cmd_run(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
