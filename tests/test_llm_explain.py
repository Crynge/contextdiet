"""The optional BYOK layer. No real network, no real keys: the transport
is injected or patched in every test, and the no-key tests booby-trap it
so any accidental network call fails loudly."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contextdiet import llm  # noqa: E402
from contextdiet.cli import main  # noqa: E402
from contextdiet.findings import analyse  # noqa: E402
from contextdiet.models import Item  # noqa: E402

LLM_ENV = ("CONTEXTDIET_LLM_API_KEY", "CONTEXTDIET_LLM_BASE_URL",
           "CONTEXTDIET_LLM_MODEL", "OPENAI_API_KEY")
CONFIG_SECRET = "config-secret-value-that-must-never-be-sent"


@contextlib.contextmanager
def llm_env(**overrides):
    env = {k: v for k, v in os.environ.items() if k not in LLM_ENV}
    env.update(overrides)
    with mock.patch.dict(os.environ, env, clear=True):
        yield


def no_network(*args, **kwargs):
    raise AssertionError("network transport called when it must not be")


def canned(text="1. Cut the bloated tool first."):
    calls = []

    def transport(url, headers, payload, timeout):
        calls.append({"url": url, "headers": headers, "payload": payload})
        return {"choices": [{"message": {"content": text}}]}

    return transport, calls


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class ResolveConfig(unittest.TestCase):
    def test_nothing_configured_is_none_not_an_error(self):
        self.assertIsNone(llm.resolve_config({}))

    def test_own_key_wins_openai_key_is_the_fallback(self):
        cfg = llm.resolve_config({"OPENAI_API_KEY": "dummy-a"})
        self.assertEqual((cfg.api_key, cfg.base_url, cfg.model),
                         ("dummy-a", llm.DEFAULT_BASE_URL, llm.DEFAULT_MODEL))
        cfg = llm.resolve_config({
            "CONTEXTDIET_LLM_API_KEY": "dummy-b", "OPENAI_API_KEY": "dummy-a",
            "CONTEXTDIET_LLM_BASE_URL": "https://llm.example.com/v1/",
            "CONTEXTDIET_LLM_MODEL": "some-model",
        })
        self.assertEqual((cfg.api_key, cfg.base_url, cfg.model),
                         ("dummy-b", "https://llm.example.com/v1", "some-model"))

    def test_base_url_alone_means_local_or_self_hosted_no_key(self):
        cfg = llm.resolve_config({"CONTEXTDIET_LLM_BASE_URL": "http://localhost:1234/v1",
                                  "CONTEXTDIET_LLM_MODEL": "local-model"})
        self.assertIsNone(cfg.api_key)
        self.assertEqual(cfg.model, "local-model")

    def test_ollama_defaults_and_model_override(self):
        cfg = llm.resolve_config({}, ollama=True)
        self.assertEqual((cfg.base_url, cfg.model, cfg.api_key),
                         ("http://localhost:11434/v1", "llama3.1", None))
        cfg = llm.resolve_config({"CONTEXTDIET_LLM_MODEL": "qwen3"}, ollama=True)
        self.assertEqual(cfg.model, "qwen3")


class Chat(unittest.TestCase):
    def test_request_shape_with_and_without_a_key(self):
        transport, calls = canned("  plan  ")
        cfg = llm.LLMConfig(base_url="https://llm.example.com/v1",
                            model="m1", api_key="dummy")
        self.assertEqual(llm.chat(cfg, [{"role": "user", "content": "hi"}],
                                  transport=transport), "plan")
        self.assertEqual(calls[0]["url"], "https://llm.example.com/v1/chat/completions")
        self.assertEqual(calls[0]["headers"], {"Authorization": "Bearer dummy"})
        self.assertEqual(calls[0]["payload"]["model"], "m1")

        transport, calls = canned()
        llm.chat(llm.resolve_config({}, ollama=True),
                 [{"role": "user", "content": "hi"}], transport=transport)
        self.assertEqual(calls[0]["headers"], {})  # local: no auth header at all

    def test_malformed_or_empty_responses_are_clear_errors(self):
        cfg = llm.LLMConfig(base_url="http://localhost:1/v1", model="m")
        for body in ({}, {"choices": []}, {"choices": [{"message": {"content": "  "}}]}):
            with self.assertRaises(llm.LLMError):
                llm.chat(cfg, [], transport=lambda *a, _b=body: _b)


class PromptBoundary(unittest.TestCase):
    def test_only_the_audit_and_bloated_descriptions_are_sent(self):
        items = [
            Item(kind="mcp_tool", name="fake/search", source="/private/path/dump.json",
                 tokens=1200, always_on_tokens=1200,
                 detail={"server": "fake"}, text="search BLOATED-DESCRIPTION " * 50),
            Item(kind="mcp_tool", name="fake/tiny", source="/private/path/dump.json",
                 tokens=40, always_on_tokens=40, text="tiny SMALL-DESCRIPTION"),
            Item(kind="rule", name="CLAUDE.md", source="/private/path/CLAUDE.md",
                 tokens=3000, always_on_tokens=3000, text="RULES-BODY-CONTENT " * 100),
            Item(kind="mcp_server", name="remote", source="/private/path/.mcp.json",
                 tokens=0, always_on_tokens=0,
                 detail={"env_keys": ["VERY_SECRET_TOKEN_NAME"],
                         "command": "run-me", "url": "https://example.com/mcp"}),
        ]
        prompt = json.dumps(llm.build_messages(items, analyse(items)))
        self.assertIn("BLOATED-DESCRIPTION", prompt)      # what gets rewritten
        self.assertIn("fake/search", prompt)
        for leaked in ("SMALL-DESCRIPTION", "RULES-BODY-CONTENT", "/private/path",
                       "VERY_SECRET_TOKEN_NAME", "run-me", "example.com"):
            self.assertNotIn(leaked, prompt)


class ExplainCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.dump = self.dir / "tools.json"
        self.dump.write_text(json.dumps({"server": "fake", "tools": [
            {"name": "search_codebase",
             "description": "Search the codebase very thoroughly indeed. " * 120,
             "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}}},
            {"name": "read_file", "description": "Read a file.",
             "inputSchema": {"type": "object"}},
        ]}))
        self.config = self.dir / "mcp.json"
        self.config.write_text(json.dumps({"mcpServers": {
            "other": {"command": "other-server",
                      "env": {"OTHER_API_TOKEN": CONFIG_SECRET}}}}))

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, *extra):
        return run_cli("scan", "--mcp-config", str(self.config),
                       "--tools-dump", str(self.dump), *extra)

    def test_no_key_full_audit_one_skip_line_exit_zero_no_network(self):
        with llm_env(), mock.patch.object(llm, "_urllib_transport", no_network):
            code, out, err = self.scan("--explain")
        self.assertEqual(code, 0)
        self.assertIn("fake/search_codebase", out)
        self.assertIn("Savings plan", out)                # the audit is complete
        self.assertEqual(err.strip().count("\n"), 0)      # exactly one line
        self.assertIn("--explain skipped", err)

    def test_no_key_does_not_mask_the_budget_gate(self):
        with llm_env(), mock.patch.object(llm, "_urllib_transport", no_network):
            code, out, err = self.scan("--explain", "--max-tokens", "100")
        self.assertEqual(code, 2)
        self.assertIn("BUDGET EXCEEDED", err)

    def test_without_explain_a_configured_key_is_never_used(self):
        with llm_env(CONTEXTDIET_LLM_API_KEY="dummy"), \
                mock.patch.object(llm, "_urllib_transport", no_network):
            code, out, err = self.scan()
        self.assertEqual((code, err), (0, ""))

    def test_mocked_endpoint_appends_plan_and_never_sees_config_secrets(self):
        transport, calls = canned("## Prioritised trim plan\nCut search_codebase.")
        with llm_env(CONTEXTDIET_LLM_API_KEY="dummy",
                     CONTEXTDIET_LLM_MODEL="m1"), \
                mock.patch.object(llm, "_urllib_transport", transport):
            code, out, err = self.scan("--explain")
        self.assertEqual(code, 0)
        self.assertIn("LLM trim plan", out)
        self.assertIn("Cut search_codebase.", out)
        self.assertEqual(len(calls), 1)
        sent = json.dumps(calls[0]["payload"])
        self.assertNotIn(CONFIG_SECRET, sent)
        self.assertNotIn("OTHER_API_TOKEN", sent)
        self.assertNotIn(str(self.dir), sent)

    def test_ollama_is_local_and_keyless(self):
        transport, calls = canned()
        with llm_env(), mock.patch.object(llm, "_urllib_transport", transport):
            code, out, err = self.scan("--explain", "--ollama")
        self.assertEqual(code, 0)
        self.assertEqual(calls[0]["url"],
                         "http://localhost:11434/v1/chat/completions")
        self.assertEqual(calls[0]["headers"], {})
        self.assertEqual(calls[0]["payload"]["model"], "llama3.1")

    def test_json_stays_valid_with_and_without_a_key(self):
        transport, _ = canned("the plan")
        with llm_env(CONTEXTDIET_LLM_API_KEY="dummy"), \
                mock.patch.object(llm, "_urllib_transport", transport):
            code, out, _ = self.scan("--explain", "--json")
        self.assertEqual(json.loads(out)["explanation"], "the plan")
        with llm_env(), mock.patch.object(llm, "_urllib_transport", no_network):
            code, out, _ = self.scan("--explain", "--json")
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)["explanation"])

    def test_dead_endpoint_is_a_note_not_a_crash(self):
        def dead(*args):
            raise llm.LLMError("could not reach http://localhost:11434/v1")

        with llm_env(), mock.patch.object(llm, "_urllib_transport", dead):
            code, out, err = self.scan("--explain", "--ollama")
        self.assertEqual(code, 0)
        self.assertIn("fake/search_codebase", out)
        self.assertIn("--explain failed", err)


if __name__ == "__main__":
    unittest.main()
