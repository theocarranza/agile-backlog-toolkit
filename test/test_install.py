import hashlib
import json
import os
import select
import shutil
import time
import tomllib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.install import (
    _MCP_JSON_HOSTS,
    _mcp_server_payloads,
    assemble_host_tree,
    detect_hosts,
    link_cli_skills,
    main,
    _replace_owned_bundle,
    merge_json_mcp,
    parse_targets,
    read_azure_org_from_mcp,
    register_antigravity_plugin,
    resolve_tool_paths,
    wire_codex_mcp,
    retire_legacy_codex_registration,
    validate_azure_org,
    wire_project_mcp,
)

ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = ROOT / "install.sh"


class TestInstallHelpers(unittest.TestCase):
    def test_assembled_host_tree_is_a_physical_complete_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            for dirname in ("common", "skills", "references", "orchestrator_core"):
                (source / dirname).mkdir(parents=True)
                (source / dirname / "marker.txt").write_text(dirname, encoding="utf-8")
            (source / ".plugin").mkdir()
            (source / ".plugin" / "plugin.json").write_text("{}", encoding="utf-8")
            (source / ".claude-plugin").mkdir()
            (source / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
            (source / ".cursor-plugin").mkdir()
            (source / ".cursor-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
            (source / ".agents" / "plugins").mkdir(parents=True)
            (source / ".agents" / "plugins" / "marketplace.json").write_text("{}", encoding="utf-8")
            (source / ".mcp.json").write_text("{}", encoding="utf-8")

            destination = assemble_host_tree(source, root / "cursor", "cursor")

            self.assertEqual(destination, root / "cursor")
            for dirname in ("common", "skills", "references", "orchestrator_core"):
                self.assertTrue((destination / dirname / "marker.txt").is_file())
                self.assertFalse((destination / dirname).is_symlink())
            self.assertTrue((destination / ".claude-plugin" / "plugin.json").is_file())
            self.assertTrue((destination / ".plugin" / "plugin.json").is_file())
            self.assertFalse((destination / ".codex-plugin").exists())

    def test_mcp_matrix_only_includes_selected_provider_servers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kwargs = {
                "proot": root / "plugin",
                "project_dir": root / "project",
                "azure_org": "org",
                "tool_paths": {"python3": "/usr/bin/python3", "npx": "/usr/bin/npx"},
            }
            matrix = {
                "local": (False, False, set()),
                "azure": (True, False, {"azure-devops"}),
                "linear": (False, True, {"linear"}),
                "both": (True, True, {"azure-devops", "linear"}),
            }
            for mode, (azure, linear, expected) in matrix.items():
                with self.subTest(mode=mode):
                    claude, cursor = _mcp_server_payloads(
                        **kwargs,
                        enable_azure=azure,
                        enable_linear=linear,
                    )
                    self.assertEqual(
                        set(claude).intersection({"azure-devops", "linear"}),
                        expected,
                    )
                    self.assertEqual(
                        set(cursor).intersection({"azure-devops", "linear"}),
                        expected,
                    )

    def test_every_required_host_gets_an_independent_complete_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            for dirname in ("common", "skills", "references", "orchestrator_core"):
                (source / dirname).mkdir(parents=True)
                (source / dirname / "resource.txt").write_text(dirname, encoding="utf-8")
            for manifest in (".plugin", ".claude-plugin", ".cursor-plugin"):
                (source / manifest).mkdir()
                (source / manifest / "plugin.json").write_text("{}", encoding="utf-8")
            (source / ".agents" / "plugins").mkdir(parents=True)
            (source / ".agents" / "plugins" / "marketplace.json").write_text("{}", encoding="utf-8")
            (source / ".mcp.json").write_text("{}", encoding="utf-8")

            for host in ("claude", "codex", "cursor"):
                with self.subTest(host=host):
                    tree = assemble_host_tree(source, root / host, host)
                    self.assertTrue((tree / ".mcp.json").is_file())
                    self.assertTrue((tree / "orchestrator_core" / "resource.txt").is_file())
                    self.assertFalse(any(path.is_symlink() for path in tree.rglob("*")))

    def test_provider_host_matrix_materializes_complete_bundles_and_selected_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            for dirname in ("common", "skills", "references", "orchestrator_core"):
                (source / dirname).mkdir(parents=True)
                (source / dirname / "resource.txt").write_text(dirname, encoding="utf-8")
            for manifest in (".plugin", ".claude-plugin", ".cursor-plugin"):
                (source / manifest).mkdir()
                (source / manifest / "plugin.json").write_text("{}", encoding="utf-8")
            (source / ".agents" / "plugins").mkdir(parents=True)
            (source / ".agents" / "plugins" / "marketplace.json").write_text("{}", encoding="utf-8")
            (source / ".mcp.json").write_text("{}", encoding="utf-8")
            modes = {
                "local": (False, False, set()),
                "azure": (True, False, {"azure-devops"}),
                "linear": (False, True, {"linear"}),
                "both": (True, True, {"azure-devops", "linear"}),
            }
            for mode, (azure, linear, expected_servers) in modes.items():
                for host in ("claude", "codex", "cursor"):
                    with self.subTest(mode=mode, host=host):
                        tree = assemble_host_tree(source, root / mode / host, host)
                        claude, cursor = _mcp_server_payloads(
                            proot=tree,
                            project_dir=root / mode / "project",
                            azure_org="org",
                            tool_paths={"python3": "/usr/bin/python3", "npx": "/usr/bin/npx"},
                            enable_azure=azure,
                            enable_linear=linear,
                        )
                        self.assertTrue((tree / "common" / "resource.txt").is_file())
                        self.assertEqual(
                            set((cursor if host == "cursor" else claude)).intersection(
                                {"azure-devops", "linear"}
                            ),
                            expected_servers,
                        )

    def test_replace_refuses_unknown_destination_and_preserves_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root / "source", root / "target"
            source.mkdir()
            target.mkdir()
            sentinel = target / "notes.md"
            sentinel.write_text("user-owned")
            with self.assertRaises(ValueError):
                _replace_owned_bundle(source, target)
            self.assertEqual(sentinel.read_text(), "user-owned")

    def test_owned_replacement_preserves_old_bundle_in_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root / "source", root / "target"
            for path in (source, target):
                (path / ".plugin").mkdir(parents=True)
                (path / ".plugin/plugin.json").write_text('{"name":"agile-backlog-toolkit"}')
            (source / "version").write_text("new")
            (target / "version").write_text("old")
            _replace_owned_bundle(source, target)
            self.assertEqual((target / "version").read_text(), "new")
            self.assertEqual(
                [p.read_text() for p in (root / ".agile-backlog-toolkit-backups").rglob("version")],
                ["old"],
            )

    @patch("scripts.install.shutil.which", return_value="/fake/claude")
    @patch("scripts.install.run_install", side_effect=OSError("simulated install failure"))
    def test_failed_upgrade_preserves_project_state(self, _install, _which) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            managed = project / ".agile-backlog-toolkit"
            managed.mkdir(parents=True)
            (managed / "config.json").write_text('{"provider_mode":"local","artifacts_path":"my-docs"}')
            user_file = project / "notes.md"
            user_file.write_text("user-owned")
            status = main(["--yes", "--from-source", "--project-dir", str(project), "--target", "claude"])
            self.assertEqual(status, 1)
            _install.assert_called_once()
            self.assertTrue((managed / "config.json").exists())
            self.assertEqual(user_file.read_text(), "user-owned")

    def test_native_codex_provider_switch_preserves_other_settings(self) -> None:
        import tomllib
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text('[features]\nfoo = true\n[mcp_servers.other]\ncommand = "echo"\n')
            local = {"agile-backlog-toolkit-orchestrator": {"command": "python3", "env": {"PYTHONPATH": "/tmp/agile-backlog-toolkit"}}}
            wire_codex_mcp(path, {**local, "linear": {"url": "https://mcp.linear.app/mcp"}}, "")
            wire_codex_mcp(path, local, "linear")
            config = tomllib.loads(path.read_text())
            self.assertEqual(config["features"], {"foo": True})
            self.assertEqual(config["mcp_servers"], {"other": {"command": "echo"}, **local})

    def test_reuses_independent_provider_without_owning_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            url = "https://mcp.linear.app/mcp"
            path.write_text(f'[mcp_servers.linear]\nurl = "{url}"\n')
            owned = wire_codex_mcp(path, {"linear": {"url": url}}, "", {})
            self.assertEqual(owned, {})
            wire_codex_mcp(path, {}, "linear", owned)
            self.assertEqual(tomllib.loads(path.read_text())["mcp_servers"]["linear"], {"url": url})

    def test_legacy_codex_duplicate_is_retired_without_touching_unrelated_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                '[plugins."agile-backlog-toolkit@personal"]\nenabled = true\n'
                '[plugins."unrelated@personal"]\nenabled = true\n'
                '[mcp_servers.orchestrator]\ncommand = "python3"\n'
                '[mcp_servers.orchestrator.env]\nPYTHONPATH = "/old/agile-backlog-toolkit"\n'
                '[mcp_servers.other]\ncommand = "echo"\n'
            )
            retire_legacy_codex_registration(path)
            data = tomllib.loads(path.read_text())
            self.assertFalse(data["plugins"]["agile-backlog-toolkit@personal"]["enabled"])
            self.assertTrue(data["plugins"]["unrelated@personal"]["enabled"])
            self.assertEqual(data["mcp_servers"], {"other": {"command":"echo"}})

    def test_json_switch_removes_only_owned_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".mcp.json"
            path.write_text(json.dumps({"mcpServers": {"linear": {"url": "https://mcp.linear.app/mcp"}, "user": {"command": "echo"}}}))
            merge_json_mcp(path, {}, "linear")
            self.assertEqual(json.loads(path.read_text())["mcpServers"], {"user": {"command": "echo"}})
            path.write_text(json.dumps({"mcpServers": {"linear": {"url": "https://mcp.linear.app/mcp"}}}))
            merge_json_mcp(path, {}, "local")
            self.assertIn("linear", json.loads(path.read_text())["mcpServers"])

    def test_link_cli_skills_links_only_missing_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source" / "skills"
            source.mkdir(parents=True)
            (source / "alpha").mkdir()
            (source / "beta").mkdir()
            destination = root / "destination"
            self.assertTrue(link_cli_skills(source.parent, destination))
            self.assertTrue((destination / "alpha").is_dir())
            self.assertFalse((destination / "alpha").is_symlink())
            (destination / "beta" / "SKILL.md").unlink(missing_ok=True)
            (destination / "beta").rmdir()
            self.assertTrue(link_cli_skills(source.parent, destination))
            self.assertTrue((destination / "beta").is_dir())
            self.assertFalse((destination / "beta").is_symlink())

    @patch("scripts.install.Path.home")
    def test_register_antigravity_wires_cli_plugin_and_skills(self, mock_home) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mock_home.return_value = root / "home"
            (root / "home/.gemini").mkdir(parents=True)
            install = root / "install"
            plugin = install  # flat Open Plugins root
            (plugin / ".plugin").mkdir(parents=True)
            (plugin / ".plugin" / "plugin.json").write_text(
                json.dumps({"name": "agile-backlog-toolkit", "version": "0.12.0", "description": "test"}),
                encoding="utf-8",
            )
            (plugin / "skills" / "amend-workitems").mkdir(parents=True)
            (plugin / "skills" / "amend-workitems" / "SKILL.md").write_text("---\nname: amend-workitems\n---\n", encoding="utf-8")
            self.assertTrue(register_antigravity_plugin(install))
            cli_plugin = root / "home" / ".gemini" / "antigravity-cli" / "plugins" / "agile-backlog-toolkit"
            self.assertEqual(json.loads((cli_plugin / "plugin.json").read_text())["name"], "agile-backlog-toolkit")
            self.assertTrue((cli_plugin / "skills" / "amend-workitems" / "SKILL.md").is_file())
            self.assertTrue((root / "home" / ".gemini" / "antigravity-cli" / "skills" / "amend-workitems" / "SKILL.md").is_file())

    def test_read_azure_org_from_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".mcp.json"
            path.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "azure-devops": {
                                "command": "npx",
                                "args": ["-y", "@azure-devops/mcp", "my-org"],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(read_azure_org_from_mcp(path), "my-org")

    def test_merge_json_mcp_preserves_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".mcp.json"
            path.write_text(
                json.dumps({"mcpServers": {"other": {"command": "echo"}}}),
                encoding="utf-8",
            )
            merge_json_mcp(path, {"azure-devops": {"command": "npx", "args": []}})
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("other", data["mcpServers"])
            self.assertIn("azure-devops", data["mcpServers"])


    def test_validate_azure_org_rejects_spaces(self) -> None:
        with self.assertRaises(ValueError):
            validate_azure_org("bad org")

    def test_parse_targets_explicit(self) -> None:
        self.assertEqual(parse_targets("cursor,codex", non_interactive=True), ["cursor", "codex"])

    def test_parse_targets_unknown_raises(self) -> None:
        with self.assertRaises(ValueError):
            parse_targets("foo", non_interactive=True)

    @patch("scripts.install.Path.home")
    def test_detect_hosts(self, mock_home) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            (home / ".cursor").mkdir()
            mock_home.return_value = home
            hosts = detect_hosts()
            self.assertIn("claude", hosts)
            self.assertIn("cursor", hosts)

    @patch("scripts.install.shutil.which")
    def test_resolve_tool_paths(self, mock_which) -> None:
        mock_which.side_effect = lambda name: {
            "python3": "/usr/bin/python3",
            "npx": "/usr/local/bin/npx",
        }.get(name)
        paths = resolve_tool_paths("python3", "npx")
        self.assertEqual(paths["python3"], "/usr/bin/python3")
        self.assertEqual(paths["npx"], "/usr/local/bin/npx")

    @patch("scripts.install.shutil.which")
    def test_resolve_tool_paths_missing_raises(self, mock_which) -> None:
        mock_which.return_value = None
        with self.assertRaises(ValueError):
            resolve_tool_paths("npx")

    @patch("scripts.install.resolve_tool_paths")
    def test_wire_project_mcp_cursor_only_skips_mcp_json(self, mock_resolve) -> None:
        mock_resolve.return_value = {"python3": "/usr/bin/python3", "npx": "/usr/local/bin/npx"}
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "app"
            project.mkdir()
            install = Path(tmp) / "install"
            (install / "orchestrator_core").mkdir(parents=True)
            wire_project_mcp(
                project,
                install_dir=install,
                azure_org=None,
                targets=["cursor"],
                enable_azure=False,
            )
            self.assertFalse((project / ".mcp.json").exists())
            cursor = json.loads((project / ".cursor" / "mcp.json").read_text())
            self.assertIn("agile-backlog-toolkit-orchestrator", cursor["mcpServers"])
            self.assertNotIn("azure-devops", cursor["mcpServers"])

    @patch("scripts.install.ensure_azure_mcp_installed", return_value=None)
    @patch("scripts.install.resolve_tool_paths")
    def test_wire_project_mcp_does_not_touch_global_cursor(self, mock_resolve, _install) -> None:
        mock_resolve.return_value = {"python3": "/usr/bin/python3", "npx": "/usr/local/bin/npx"}
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            project = Path(tmp) / "app"
            project.mkdir()
            install = Path(tmp) / "install"
            (install / "orchestrator_core").mkdir(parents=True)
            global_mcp = home / ".cursor" / "mcp.json"
            global_mcp.parent.mkdir(parents=True)
            global_mcp.write_text(
                json.dumps({"mcpServers": {"dart": {"command": "/bin/dart", "args": []}}}),
                encoding="utf-8",
            )
            with patch("scripts.install.Path.home", return_value=home):
                wire_project_mcp(
                    project,
                    install_dir=install,
                    azure_org="my-org",
                    targets=["cursor"],
                    enable_azure=True,
                )
            self.assertEqual(
                json.loads(global_mcp.read_text(encoding="utf-8")),
                {"mcpServers": {"dart": {"command": "/bin/dart", "args": []}}},
            )

    def test_mcp_json_hosts_excludes_cursor(self) -> None:
        self.assertNotIn("cursor", _MCP_JSON_HOSTS)


class TestInstallShBootstrap(unittest.TestCase):
    def test_help_documents_only_full_installer(self) -> None:
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        combined = (proc.stdout + proc.stderr).lower()
        self.assertNotIn("adapters/cursor/install.sh", combined)
        self.assertIn("azure-org", combined)
        self.assertNotIn("wire-project-mcp", combined)

    def test_legacy_flags_forward_to_python_installer(self) -> None:
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        # Direct legacy path: flags beginning with '-' exec scripts/install.py
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--help"],
            # install.sh --help is usage; use a flag install.py understands via dash branch
            capture_output=True,
            text=True,
            check=False,
        )
        # Explicit forward: -h is handled by usage; use --azure-org help via install.py -h through dash
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "-h"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        # Forward -y noninteractive missing org should reach install.py and fail there
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "-y", "--provider", "azure", "--project-dir", "/tmp"],
            capture_output=True,
            text=True,
            check=False,
        )
        combined = (proc.stdout + proc.stderr).lower()
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue(
            "azure-org" in combined or "error" in combined,
            msg=combined[:500],
        )


@unittest.skipUnless(shutil.which("codex") and os.name == "posix", "native Codex CLI unavailable")
class TestActualCodexInstall(unittest.TestCase):
    def test_full_stack_native_install_upgrade_and_provider_switch(self) -> None:
        """Real installer and host API; no model call, network auth, or user's home."""
        with tempfile.TemporaryDirectory(prefix="agile-native-host-") as tmp:
            root = Path(tmp)
            home, project = root / "home", root / "project"
            codex_home = home / ".codex"
            codex_home.mkdir(parents=True)
            project.mkdir()
            subprocess.run(["git", "init", "-q", str(project)], check=True)
            (codex_home / "config.toml").write_text(
                f'[projects."{project}"]\ntrust_level = "trusted"\n'
            )
            env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(codex_home),
                   "AGENTS_HOME": str(home / ".agents")}
            def run(args, input=None):
                result = subprocess.run(args, cwd=project, env=env, input=input,
                                        capture_output=True, text=True, timeout=90)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                return result.stdout

            run(["bash", str(INSTALL_SH)], input="\ncodex\nlocal\nAI_Codex\n\n")
            marketplace = home / ".agents/plugins/agile-backlog-toolkit-codex-marketplace"
            receipt = json.loads((marketplace / "BUILD-MANIFEST.json").read_text())
            relpath = "plugins/agile-backlog-toolkit/.mcp.json"
            self.assertEqual(receipt["files"][relpath], hashlib.sha256((marketplace / relpath).read_bytes()).hexdigest())
            config_path = project / ".codex/config.toml"
            mailbox = project / ".agentic/workflow_prompts"
            (mailbox / "preserve.md").write_text("existing user data")
            with config_path.open("a") as handle:
                handle.write('\n[features]\nexperimental_use_rmcp_client = true\n')
            # Non-interactive upgrades reuse host, provider and artifacts choices.
            run(["bash", str(INSTALL_SH), "--yes", "--provider", "linear"])
            self.assertIn("linear", tomllib.loads(config_path.read_text())["mcp_servers"])
            run(["bash", str(INSTALL_SH), "--yes", "--provider", "local"])
            final = tomllib.loads(config_path.read_text())
            self.assertTrue(final["features"]["experimental_use_rmcp_client"])
            self.assertEqual(set(final["mcp_servers"]), {"agile-backlog-toolkit-orchestrator"})
            self.assertEqual((mailbox / "preserve.md").read_text(), "existing user data")
            self.assertIn("provider_mode : local", run([str(home / ".local/bin/agile-backlog-toolkit"), "config", "--show"]))
            listing = json.loads(run(["codex", "mcp", "list", "--json"]))
            self.assertEqual([server["name"] for server in listing], ["agile-backlog-toolkit-orchestrator"])
            self.assertEqual(listing[0]["transport"]["env"]["CODEX_PROJECT_ROOT"], str(project))
            self.assertEqual(listing[0]["transport"]["env"]["AGILE_NATIVE_HOST"], "codex")
            self.assertTrue(Path(listing[0]["transport"]["env"]["AGILE_CODEX_EXECUTABLE"]).is_file())
            runtime_root = marketplace / "plugins" / "agile-backlog-toolkit"
            self.assertTrue((runtime_root / "orchestrator_core/native_worker.py").is_file())
            self.assertTrue((runtime_root / "references/native-worker-contract.md").is_file())
            with (root / "app-server.stderr").open("w") as errors:
                app = subprocess.Popen(["codex", "app-server"], cwd=project, env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                    text=True, bufsize=1)
                def request(ident, method, params):
                    app.stdin.write(json.dumps({"id": ident, "method": method, "params": params})+"\n")
                    app.stdin.flush()
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        if not select.select([app.stdout], [], [], 1)[0]:
                            continue
                        line = app.stdout.readline()
                        if not line:
                            break
                        response = json.loads(line)
                        if response.get("id") == ident:
                            self.assertNotIn("error", response)
                            return response["result"]
                    self.fail(f"Native app-server timed out: {method}")
                try:
                    request(1, "initialize", {"clientInfo":{"name":"agile-install-test","version":"1"},
                            "capabilities":{"experimentalApi":True}})
                    app.stdin.write('{"method":"initialized","params":{}}\n')
                    app.stdin.flush()
                    data = request(2, "skills/list", {"cwds":[str(project)],"forceReload":True})
                    names = {x["name"] for entry in data["data"] for x in entry["skills"]
                             if x["name"].startswith("agile-backlog-toolkit:")}
                    expected = {"agile-backlog-toolkit:" + path.parent.name for path in (ROOT/"skills").glob("*/SKILL.md")}
                    self.assertEqual(names, expected)
                    status = request(3, "mcpServerStatus/list",
                        {"serverName":"agile-backlog-toolkit-orchestrator","detail":"toolsAndAuthOnly"})
                    self.assertEqual(len(status["data"]), 1)
                    tools = set(status["data"][0]["tools"])
                    self.assertIn("refine-backlog", tools)
                    self.assertIn("inspect-artifact", tools)
                    self.assertEqual(len(tools), len(expected) + 1)
                finally:
                    app.terminate()
                    app.wait(timeout=10)
                    app.stdin.close()
                    app.stdout.close()


if __name__ == "__main__":
    unittest.main()
