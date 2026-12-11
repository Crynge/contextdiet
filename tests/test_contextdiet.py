import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contextdiet.cli import main  # noqa: E402
from contextdiet.findings import analyse, similarity  # noqa: E402
from contextdiet.probe import ProbeError, probe_server  # noqa: E402
from contextdiet.models import ServerConfig  # noqa: E402
from contextdiet.scan import (  # noqa: E402
    ScanError, load_mcp_config, load_tools_dump, scan_rules, scan_skills,
    server_item, tools_from_dump,
)
from contextdiet.tokens import estimate_tokens  # noqa: E402

FAKE = ROOT / "examples" / "fake_mcp_server.py"
SECRET = "DO-NOT-PRINT-test-value-12345"


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Tokens(unittest.TestCase):
    def test_empty_and_rule_of_thumb(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("a" * 400), 100)
        self.assertGreater(estimate_tokens("नमस्ते" * 50), estimate_tokens("a" * 300) // 2)


class Configs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_claude_json_with_projects_and_secret_redaction(self):
        path = self.write("claude.json", json.dumps({
            "mcpServers": {"a": {"command": "x", "args": ["-y"], "env": {"API_KEY": SECRET}}},
            "projects": {"/work": {"mcpServers": {
                "b": {"type": "http", "url": f"https://user:{SECRET}@example.com/mcp?token={SECRET}"}}}},
        }))
        servers = load_mcp_config(path)
        self.assertEqual({s.name for s in servers}, {"a", "b"})
        self.assertEqual(servers[0].env_keys, ["API_KEY"])
        blob = json.dumps([s.to_dict() for s in servers]) + json.dumps(
            [server_item(s).to_dict() for s in servers])
        self.assertNotIn(SECRET, blob)
        self.assertEqual(servers[1].url, "https://example.com/mcp")

    def test_toml_and_bad_files(self):
        path = self.write("config.toml",
                          '[mcp_servers.fake]\ncommand = "python3"\nargs = ["s.py"]\n'
                          f'[mcp_servers.fake.env]\nKEY = "{SECRET}"\n')
        (server,) = load_mcp_config(path)
        self.assertEqual((server.name, server.command, server.env_keys), ("fake", "python3", ["KEY"]))
        self.assertNotIn(SECRET, json.dumps(server.to_dict()))
        with self.assertRaises(ScanError):
            load_mcp_config(self.dir / "missing.json")
        with self.assertRaises(ScanError):
            load_mcp_config(self.write("bad.json", "{nope"))

    def test_tools_dump_shapes(self):
        tool = {"name": "t", "description": "does a thing", "inputSchema": {"type": "object"}}
        for data, name in [
            ({"tools": [tool]}, "t"),
            ({"jsonrpc": "2.0", "id": 2, "result": {"tools": [tool]}}, "t"),
            ([tool], "t"),
            ({"server": "s", "tools": [tool]}, "s/t"),
            ({"s": [tool]}, "s/t"),
            ({"s": {"tools": [tool]}}, "s/t"),
        ]:
            (item,) = tools_from_dump(data, "dump")
            self.assertEqual(item.name, name)
            self.assertEqual(item.tokens, item.always_on_tokens)
            self.assertGreater(item.tokens, 0)
        with self.assertRaises(ScanError):
            tools_from_dump({"nothing": 1}, "dump")

    def test_skills_split_and_rules_dir(self):
        self.write("skills/one/SKILL.md",
                   "---\nname: one\ndescription: Does one thing well.\n---\n\n" + "Body text here. " * 40)
        (skill,) = scan_skills(self.dir / "skills")
        self.assertEqual(skill.name, "one")
        self.assertGreater(skill.on_demand_tokens, skill.always_on_tokens)
        self.assertEqual(skill.tokens, skill.always_on_tokens + skill.on_demand_tokens)
        self.write("rules/a.mdc", "Always test.")
        self.write("rules/b.md", "Never guess.")
        self.assertEqual({i.name for i in scan_rules(self.dir / "rules")}, {"a.mdc", "b.md"})


class Findings(unittest.TestCase):
    def test_oversized_duplicates_unmeasured_and_plan(self):
        items = tools_from_dump({"server": "s", "tools": [
            {"name": "big", "description": "word " * 600, "inputSchema": {}},
            {"name": "read", "description": "Read a file from disk as text.", "inputSchema": {}},
            {"name": "read2", "description": "Read a file from disk as text.", "inputSchema": {}},
        ]}, "dump")
        items.append(server_item(ServerConfig(name="ghost", source="cfg", command="x")))
        result = analyse(items)
        types = [f["type"] for f in result["findings"]]
        self.assertIn("oversized", types)
        self.assertIn("near_duplicate", types)
        self.assertIn("unmeasured_server", types)
        self.assertEqual(result["totals"]["unmeasured_servers"], 1)
        self.assertGreater(result["savings_plan"][0]["estimated_saving_tokens"], 0)
        # unmeasured servers contribute no invented tokens
        self.assertEqual(result["totals"]["tokens"], sum(i.tokens for i in items[:3]))

    def test_similarity_bounds(self):
        self.assertEqual(similarity("a b c", "a b c"), 1.0)
        self.assertEqual(similarity("", "x"), 0.0)
        self.assertLess(similarity("alpha beta", "gamma delta"), 0.5)


class Probe(unittest.TestCase):
    def test_fake_server_round_trip(self):
        server = ServerConfig(name="fake", source="test",
                              command=sys.executable, args=[str(FAKE)])
        tools = probe_server(server, timeout=10)
        self.assertEqual([t["name"] for t in tools],
                         ["search_codebase", "read_file", "read_file_contents"])

    def test_remote_and_dead_servers_fail_clearly(self):
        with self.assertRaises(ProbeError):
            probe_server(ServerConfig(name="r", source="t", transport="http"))
        with self.assertRaises(ProbeError):
            probe_server(ServerConfig(name="x", source="t", command="/nonexistent/binary-xyz"))
        with self.assertRaises(ProbeError):  # exits immediately
            probe_server(ServerConfig(name="d", source="t", command=sys.executable,
                                      args=["-c", "raise SystemExit(3)"]), timeout=5)
        with self.assertRaises(ProbeError):  # never answers
            probe_server(ServerConfig(name="s", source="t", command=sys.executable,
                                      args=["-c", "import time; time.sleep(30)"]), timeout=0.5)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "mcp.json"
        self.config.write_text(json.dumps({"mcpServers": {
            "fake": {"command": sys.executable, "args": [str(FAKE)],
                     "env": {"API_KEY": SECRET}},
            "remote": {"type": "http", "url": "https://example.com/mcp"},
        }}))
        self.dump = self.dir / "dump.json"
        self.dump.write_text(json.dumps({"server": "fake", "tools": [
            {"name": "big", "description": "word " * 600, "inputSchema": {}}]}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_json_never_prints_secret(self):
        code, out, _ = run_cli("scan", "--mcp-config", str(self.config),
                               "--tools-dump", str(self.dump), "--json")
        self.assertEqual(code, 0)
        self.assertNotIn(SECRET, out)
        data = json.loads(out)
        self.assertEqual(data["totals"]["unmeasured_servers"], 1)  # remote only

    def test_config_only_inventory_keeps_keys_not_values(self):
        code, out, _ = run_cli("scan", "--mcp-config", str(self.config), "--json")
        self.assertEqual(code, 0)
        self.assertIn("API_KEY", out)
        self.assertNotIn(SECRET, out)
        self.assertEqual(json.loads(out)["totals"]["tokens"], 0)

    def test_budget_gate_exit_codes_and_scope(self):
        code, _, err = run_cli("scan", "--tools-dump", str(self.dump), "--max-tokens", "100")
        self.assertEqual(code, 2)
        self.assertIn("BUDGET EXCEEDED", err)
        code, _, _ = run_cli("scan", "--tools-dump", str(self.dump), "--max-tokens", "100000")
        self.assertEqual(code, 0)

    def test_markdown_report_and_probe_dump_out(self):
        report = self.dir / "report.md"
        code, _, _ = run_cli("scan", "--tools-dump", str(self.dump), "--markdown", str(report))
        self.assertEqual(code, 0)
        self.assertIn("# contextdiet report", report.read_text())
        self.assertIn("Savings plan", report.read_text())

        dump_out = self.dir / "probed.json"
        code, out, _ = run_cli("probe", "fake", "--mcp-config", str(self.config),
                               "--dump-out", str(dump_out))
        self.assertEqual(code, 0)
        self.assertIn("fake/search_codebase", out)
        self.assertNotIn(SECRET, out + dump_out.read_text())
        self.assertEqual(len(load_tools_dump(dump_out)), 3)

    def test_scan_with_probe_all_skips_measured_inventory(self):
        only_fake = self.dir / "only.json"
        only_fake.write_text(json.dumps({"mcpServers": {
            "fake": {"command": sys.executable, "args": [str(FAKE)]}}}))
        code, out, _ = run_cli("scan", "--mcp-config", str(only_fake),
                               "--probe", "all", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["totals"]["unmeasured_servers"], 0)

    def test_unknown_server_and_defaults(self):
        code, _, err = run_cli("probe", "nope", "--mcp-config", str(self.config))
        self.assertEqual(code, 1)
        self.assertIn("known:", err)
        code, out, _ = run_cli("defaults")
        self.assertEqual(code, 0)
        self.assertIn("~/.claude.json", out)


if __name__ == "__main__":
    unittest.main()
