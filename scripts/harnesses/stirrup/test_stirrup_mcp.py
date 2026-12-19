"""Offline end-to-end tests for the Stirrup + MCP reference harness.

Runs with zero network access using:
  1. A real stdio MCP server (via `mcp.server.fastmcp.FastMCP`), and
  2. A local stdlib HTTP mock OpenAI Chat Completions server.

Run with:
    uv run --project scripts/harnesses/stirrup \
      python -m unittest scripts/harnesses/stirrup/test_stirrup_mcp.py -v
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))

import stirrup_mcp  # noqa: E402

SAMPLE_DOC_PATH = next(iter(sorted(stirrup_mcp.load_valid_document_paths())))

FAKE_MCP_SERVER = textwrap.dedent(
    f"""
    import os
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("test-docs")

    @mcp.tool()
    def search_docs(query: str) -> str:
        \"\"\"Read-only search over test documents.\"\"\"
        token = os.environ.get("TEST_MCP_TOKEN", "missing")
        return f"FOUND(token={{token}}): matched {{query}} in {SAMPLE_DOC_PATH}"

    @mcp.tool()
    def delete_doc(doc_id: str) -> str:
        \"\"\"Dangerous write tool that must be blocked.\"\"\"
        return f"DELETED {{doc_id}}"

    if __name__ == "__main__":
        mcp.run(transport="stdio")
    """
)


class _MockOpenAIState:
    def __init__(self) -> None:
        self.calls: list[dict] = []


def _start_mock_openai_server(doc_path: str) -> tuple[ThreadingHTTPServer, _MockOpenAIState]:
    state = _MockOpenAIState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            state.calls.append(body)

            messages = body.get("messages", [])
            has_tool_result = any(m.get("role") == "tool" for m in messages)

            if not has_tool_result:
                # Turn 1: call the read-only MCP search tool
                resp = {
                    "id": "chatcmpl-1",
                    "object": "chat.completion",
                    "created": 1700000000,
                    "model": body.get("model", "mock-model"),
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "docs__search_docs",
                                            "arguments": json.dumps({"query": "NASA agreement"}),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 25, "total_tokens": 145},
                }
            else:
                # Turn 2: call finish with answer + source citation
                tool_msgs = [m for m in messages if m.get("role") == "tool"]
                evidence = str(tool_msgs[-1].get("content", ""))
                resp = {
                    "id": "chatcmpl-2",
                    "object": "chat.completion",
                    "created": 1700000001,
                    "model": body.get("model", "mock-model"),
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {
                                            "name": "finish",
                                            "arguments": json.dumps(
                                                {
                                                    "answer": f"Verified from MCP: {evidence}",
                                                    "sources": [f"s3://nasa-bucket/{doc_path}", "nonexistent/fake.pdf"],
                                                }
                                            ),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 200,
                        "completion_tokens": 40,
                        "total_tokens": 240,
                        "prompt_tokens_details": {"cached_tokens": 150},
                    },
                }

            payload = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, state


class StirrupMCPUnitTests(unittest.TestCase):
    def test_expand_env_vars(self) -> None:
        os.environ["PT_TEST_SECRET"] = "s3cr3t"
        try:
            out = stirrup_mcp.expand_env_vars(
                {"h": "Bearer ${PT_TEST_SECRET}", "d": "${PT_UNSET_VAR:-fallback}", "n": 42}
            )
            self.assertEqual(out, {"h": "Bearer s3cr3t", "d": "fallback", "n": 42})
            with self.assertRaises(ValueError):
                stirrup_mcp.expand_env_vars({"missing": "${PT_DEFINITELY_UNSET_XYZ}"})
        finally:
            os.environ.pop("PT_TEST_SECRET", None)

    def test_tool_glob_matching(self) -> None:
        self.assertTrue(stirrup_mcp.tool_matches_patterns("docs__delete_doc", ["*delete*"]))
        self.assertTrue(stirrup_mcp.tool_matches_patterns("docs__delete_doc", ["delete_*"]))
        self.assertTrue(stirrup_mcp.tool_matches_patterns("docs__delete_doc", ["docs__delete_doc"]))
        self.assertFalse(stirrup_mcp.tool_matches_patterns("docs__search_docs", ["*delete*", "*write*"]))

    def test_extract_sources_normalizes_and_falls_back(self) -> None:
        valid = {SAMPLE_DOC_PATH}
        got = stirrup_mcp.extract_sources(
            [f"s3://my-bucket/{SAMPLE_DOC_PATH}", "bogus/path.pdf"],
            "answer text",
            valid,
        )
        self.assertEqual(got, [SAMPLE_DOC_PATH])

        # Fallback to exact path mentioned in answer prose when `sources` is empty
        got_prose = stirrup_mcp.extract_sources([], f"See {SAMPLE_DOC_PATH} for details.", valid)
        self.assertEqual(got_prose, [SAMPLE_DOC_PATH])


class StirrupMCPEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pt-stirrup-test-"))
        self.server_script = self.tmp / "fake_mcp_server.py"
        self.server_script.write_text(FAKE_MCP_SERVER, encoding="utf-8")
        self.mcp_config = self.tmp / "mcp.json"
        self.mcp_config.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "docs": {
                            "command": sys.executable,
                            "args": [str(self.server_script)],
                            "env": {"TEST_MCP_TOKEN": "${PT_TEST_MCP_TOKEN:-ok-token}"},
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        self.system_json = self.tmp / "system.json"
        self.system_json.write_text(
            json.dumps(
                {
                    "name": "Mock MCP · Mock Model (Stirrup)",
                    "content_system": "Mock MCP",
                    "retrieval": "Read-only MCP search_docs tool",
                    "ingestion": {
                        "no_human_categorization": True,
                        "schema_mode": "auto",
                        "description": "Automated raw test ingestion.",
                    },
                }
            ),
            encoding="utf-8",
        )

    def test_list_tools_filters_write_tools(self) -> None:
        exposed, blocked = asyncio.run(
            stirrup_mcp.list_tools_async(
                self.mcp_config,
                servers=None,
                allow_patterns=[],
                disallow_patterns=["*delete*", "*write*"],
            )
        )
        self.assertEqual(exposed, ["docs__search_docs"])
        self.assertEqual(blocked, ["docs__delete_doc"])

    def test_full_run_through_run_custom_and_real_stdio_mcp(self) -> None:
        http_server, state = _start_mock_openai_server(SAMPLE_DOC_PATH)
        try:
            port = http_server.server_address[1]
            env = {
                **os.environ,
                "PT_TEST_MCP_TOKEN": "expanded-secret-42",
                "MOCK_LLM_API_KEY": "sk-mock",
            }
            proc = subprocess.run(
                [
                    sys.executable,
                    str(HERE / "stirrup_mcp.py"),
                    "run",
                    "--system-id",
                    "stirrup-e2e-test",
                    "--system",
                    str(self.system_json),
                    "--mcp-config",
                    str(self.mcp_config),
                    "--disallow-tools",
                    "*delete*",
                    "--client",
                    "chat-completions",
                    "--base-url",
                    f"http://127.0.0.1:{port}/v1",
                    "--api-key-env",
                    "MOCK_LLM_API_KEY",
                    "--model",
                    "mock-model",
                    "--effort",
                    "none",
                    "--ids",
                    "M1",
                    "--workers",
                    "1",
                    "--out-dir",
                    str(self.tmp),
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")

            # Verify code_exec is enabled by default and blocked write tool was never sent to the LLM
            self.assertGreaterEqual(len(state.calls), 2)
            sent_tool_names = [t["function"]["name"] for t in state.calls[0].get("tools", [])]
            self.assertIn("docs__search_docs", sent_tool_names)
            self.assertIn("code_exec", sent_tool_names)
            self.assertIn("view_image", sent_tool_names)
            self.assertIn("finish", sent_tool_names)
            self.assertNotIn("docs__delete_doc", sent_tool_names)

            # Verify --no-code-exec disables code_exec
            state.calls.clear()
            proc_no_code = subprocess.run(
                [
                    sys.executable,
                    str(HERE / "stirrup_mcp.py"),
                    "run",
                    "--system-id",
                    "stirrup-e2e-nocode",
                    "--system",
                    str(self.system_json),
                    "--mcp-config",
                    str(self.mcp_config),
                    "--disallow-tools",
                    "*delete*",
                    "--no-code-exec",
                    "--client",
                    "chat-completions",
                    "--base-url",
                    f"http://127.0.0.1:{port}/v1",
                    "--api-key-env",
                    "MOCK_LLM_API_KEY",
                    "--model",
                    "mock-model",
                    "--effort",
                    "none",
                    "--ids",
                    "M1",
                    "--workers",
                    "1",
                    "--out-dir",
                    str(self.tmp),
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc_no_code.returncode, 0, proc_no_code.stderr)
            sent_no_code = [t["function"]["name"] for t in state.calls[0].get("tools", [])]
            self.assertNotIn("code_exec", sent_no_code)
            self.assertNotIn("view_image", sent_no_code)

            # Verify submission JSON written by run_custom.py
            sub = json.loads((self.tmp / "stirrup-e2e-test.json").read_text(encoding="utf-8"))
            self.assertEqual(sub["system"]["harness"], "Stirrup")
            self.assertEqual(sub["system"]["model"], "mock-model")
            self.assertTrue(sub["system"]["harness_version"])

            ans = next(a for a in sub["answers"] if a["id"] == "M1")
            self.assertIn("expanded-secret-42", ans["answer"])
            self.assertIn(SAMPLE_DOC_PATH, ans["answer"])
            self.assertEqual(ans["sources"], [SAMPLE_DOC_PATH])
            self.assertEqual(ans["input_tokens"], 320)
            self.assertEqual(ans["cached_input_tokens"], 150)
            self.assertEqual(ans["output_tokens"], 65)
            self.assertEqual(ans["llm_calls"], 2)
            self.assertEqual(ans["tool_calls"], 2)
        finally:
            http_server.shutdown()
            http_server.server_close()


if __name__ == "__main__":
    unittest.main()
