#!/usr/bin/env python3
"""Install and wire agile-backlog-toolkit with minimal prompts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tomllib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

INSTALL_DIR = Path.home() / ".agile-backlog-toolkit"
PLUGIN_NAME = "agile-backlog-toolkit"
MARKETPLACE_NAME = "agile-backlog-toolkit"
PLUGIN_SOURCE_DIR = "."
PLUGIN_BUNDLE_DIRS = ("common", "skills", "references", "orchestrator_core", "bin")
ALL_TARGETS = ("claude", "cursor", "codex", "antigravity")
LINEAR_MCP_URL = "https://mcp.linear.app/mcp"

_COPY_IGNORE = shutil.ignore_patterns(
    ".git",
    "__pycache__",
    "*.pyc",
    ".superpowers",
    ".agentic",
    "node_modules",
    ".obsidian",
    "dist",
    ".agile-backlog-toolkit-backups",
    ".pytest_cache",
    ".github",
    "AI_Codex_AgileWorkflowMarketplace",
    "test",
    "tests",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def _prompt(text: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        try:
            value = input(f"{text}{suffix}: ").strip()
        except EOFError:
            raise ValueError(f"Input ended while requesting {text}; use --yes for unattended installation.")
        if value:
            return value
        if default is not None:
            return default
        print("  (required)")


def _yes_no(text: str, default: bool = True) -> bool:
    hint = "Y/n" if default else "y/N"
    try:
        value = input(f"{text} [{hint}]: ").strip().lower()
    except EOFError:
        return False
    if not value:
        return default
    return value in {"y", "yes"}


def detect_hosts() -> list[str]:
    home = Path.home()
    hosts: list[str] = []
    if shutil.which("claude") or (home / ".claude").is_dir():
        hosts.append("claude")
    if shutil.which("cursor-agent") or (home / ".cursor").is_dir():
        hosts.append("cursor")
    if shutil.which("codex") or (home / ".codex").is_dir():
        hosts.append("codex")
    if (home / ".gemini").is_dir():
        hosts.append("antigravity")
    return hosts


def parse_targets(raw: str | None, *, non_interactive: bool) -> list[str]:
    if raw in (None, "", "all-agents", "all"):
        detected = detect_hosts()
        if not detected:
            raise ValueError("No supported host detected; install a host first or specify --target.")
        return detected
    targets = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if not targets:
        raise ValueError("Select at least one installed host.")
    unknown = [t for t in targets if t not in ALL_TARGETS]
    if unknown:
        raise ValueError(f"Unknown target(s): {', '.join(unknown)}. Use: {', '.join(ALL_TARGETS)}")
    return list(dict.fromkeys(targets))


def read_azure_org_from_mcp(mcp_path: Path) -> str | None:
    if not mcp_path.is_file():
        return None
    try:
        data = json.loads(mcp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    servers = data.get("mcpServers", {})
    for key in ("azure-devops", "Azure DevOps", "azure_devops"):
        entry = servers.get(key)
        if not isinstance(entry, dict):
            continue
        args = entry.get("args", [])
        if isinstance(args, list) and args:
            return str(args[-1])
    return None


def validate_source_package(source_root: Path) -> tuple[str, ...]:
    """Validate a staged package before any installed state is removed."""
    proot = plugin_root(source_root)
    required = (
        proot / ".plugin" / "plugin.json",
        proot / ".claude-plugin" / "plugin.json",
        proot / ".cursor-plugin" / "plugin.json",
        proot / ".agents" / "plugins" / "marketplace.json",
        proot / ".mcp.json",
        proot / "common" / "artifact-schema.json",
        proot / "skills",
        proot / "skills/refine-backlog/SKILL.md",
        proot / "skills/refine-backlog/manifest.json",
        proot / "orchestrator_core" / "__init__.py",
        proot / "orchestrator_core" / "native_worker.py",
        proot / "orchestrator_core" / "native_refinement.py",
        proot / "orchestrator_core" / "review_app.py",
        proot / "orchestrator_core" / "review_app.html",
        proot / "references" / "native-worker-contract.md",
        proot / "bin/agile-backlog-toolkit",
    )
    errors = tuple(f"missing package resource: {path}" for path in required if not path.exists())
    if (proot / ".codex-plugin").exists():
        errors = errors + (".codex-plugin is retired; use .agents/plugins/marketplace.json",)
    if errors:
        return errors
    try:
        manifests = (
            json.loads((proot / ".plugin" / "plugin.json").read_text(encoding="utf-8")),
            json.loads((proot / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")),
            json.loads((proot / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8")),
        )
        schema = json.loads((proot / "common" / "artifact-schema.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (f"invalid staged package JSON: {exc}",)
    identities = {(manifest.get("name"), manifest.get("version")) for manifest in manifests}
    if len(identities) != 1 or next(iter(identities))[0] != PLUGIN_NAME:
        return ("Open Plugins host manifests must share the agile-backlog-toolkit identity and version",)
    if schema.get("title") is None:
        return ("artifact schema has no title",)
    return ()


def _replace_owned_bundle(source: Path, destination: Path) -> None:
    """Replace a validated plugin bundle, keeping a recoverable old copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or (destination / ".git").exists():
            raise ValueError(f"Refusing to replace a symlink or checkout: {destination}")
        owned = any(
            (destination / manifest).is_file()
            and json.loads((destination / manifest).read_text(encoding="utf-8")).get("name") in
            {PLUGIN_NAME, MARKETPLACE_NAME, "agile-backlog-toolkit-local"}
            for manifest in (
                ".plugin/plugin.json", ".claude-plugin/plugin.json", ".cursor-plugin/plugin.json",
                ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json", "plugin.json",
            )
        )
        if not owned:
            raise ValueError(f"Cannot verify installation ownership at {destination}")
    with tempfile.TemporaryDirectory(prefix=".agile-staging-", dir=destination.parent) as tmp:
        staged = Path(tmp) / "package"
        shutil.copytree(source, staged, ignore=_COPY_IGNORE)
        backup = None
        if destination.exists():
            archive = destination.parent / ".agile-backlog-toolkit-backups"
            archive.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix=destination.name + "-", dir=archive)) / "package"
            destination.rename(backup)
        try:
            staged.rename(destination)
        except OSError:
            if backup is not None:
                backup.rename(destination)
            raise


def install_marketplace(source_root: Path, install_dir: Path) -> None:
    if source_root.resolve() != install_dir.resolve():
        _replace_owned_bundle(source_root, install_dir)


def plugin_root(install_dir: Path) -> Path:
    """Flat Open Plugins root — skills, orchestrator_core, and manifests live at install_dir."""
    match PLUGIN_SOURCE_DIR:
        case "." | "":
            return install_dir
        case relative:
            return install_dir / relative


def plugin_version(install_dir: Path) -> str:
    for manifest in (
        plugin_root(install_dir) / ".plugin" / "plugin.json",
        plugin_root(install_dir) / ".claude-plugin" / "plugin.json",
        plugin_root(install_dir) / ".cursor-plugin" / "plugin.json",
    ):
        if manifest.is_file():
            try:
                return json.loads(manifest.read_text(encoding="utf-8")).get("version", "0.0.0")
            except (OSError, json.JSONDecodeError):
                continue
    return "0.0.0"


def _load_plugin_manifest(proot: Path) -> dict:
    for manifest in (
        proot / ".plugin" / "plugin.json",
        proot / ".claude-plugin" / "plugin.json",
        proot / ".cursor-plugin" / "plugin.json",
    ):
        if manifest.is_file():
            return json.loads(manifest.read_text(encoding="utf-8"))
    return {"name": PLUGIN_NAME, "version": "0.0.0", "description": ""}


def copy_plugin_bundle(proot: Path, dest: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="agile-host-bundle-") as tmp:
        bundle = Path(tmp) / "plugin"
        bundle.mkdir()
        for rel in (*PLUGIN_BUNDLE_DIRS, ".mcp.json", ".plugin", ".claude-plugin", ".cursor-plugin", ".agents"):
            src = proot / rel
            if src.is_file():
                shutil.copy2(src, bundle / rel)
            elif src.is_dir():
                shutil.copytree(src, bundle / rel, ignore=_COPY_IGNORE)
        # Project integration registers the orchestrator once; avoid a second host-bundled server.
        (bundle / ".mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
        _replace_owned_bundle(bundle, dest)


def assemble_host_tree(proot: Path, destination: Path, target: str) -> Path:
    """Materialize a host-owned, self-contained plugin tree without symlinks."""
    copy_plugin_bundle(proot, destination)
    return destination


def link_cli_skills(proot: Path, destination: Path) -> bool:
    """Expose every bundled skill through a host CLI's native skills directory."""
    skills = proot / "skills"
    if not skills.is_dir():
        return False
    destination.mkdir(parents=True, exist_ok=True)
    linked = False
    for skill in sorted(path for path in skills.iterdir() if path.is_dir()):
        target = destination / skill.name
        shutil.copytree(skill, target, ignore=_COPY_IGNORE, dirs_exist_ok=True)
        linked = True
    return linked


def refresh_materialized_build_manifest(build: Path, changed: Path) -> None:
    """Keep installer materialization traceable to the actual installed bytes."""
    path = build / "BUILD-MANIFEST.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["files"][changed.relative_to(build).as_posix()] = hashlib.sha256(changed.read_bytes()).hexdigest()
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def register_claude_plugin(install_dir: Path) -> bool:
    claude = shutil.which("claude")
    if not claude:
        raise ValueError("Claude Code CLI not found; install Claude Code before selecting this host.")
    destination = Path(os.environ.get("AGENTS_HOME", Path.home() / ".agents")).expanduser() / "plugins" / "agile-backlog-toolkit-claude-marketplace"
    with tempfile.TemporaryDirectory(prefix="agile-claude-build-") as tmp:
        build = Path(tmp) / "marketplace"
        subprocess.run([sys.executable, str(install_dir / "adapters/claude/build_plugin.py"),
                        "--output", str(build), "--no-zip"], check=True)
        # Project .mcp.json controls provider selection and explicit project root.
        mcp = build / "plugins" / PLUGIN_NAME / ".mcp.json"
        mcp.write_text('{"mcpServers": {}}\n', encoding="utf-8")
        refresh_materialized_build_manifest(build, mcp)
        _replace_owned_bundle(build, destination)
    subprocess.run([claude, "plugin", "marketplace", "add", str(destination)], check=True)
    subprocess.run([claude, "plugin", "install", f"{PLUGIN_NAME}@agile-backlog-toolkit-local"], check=True)
    return True


def register_cursor_plugin(install_dir: Path) -> bool:
    home = Path(os.environ.get("CURSOR_HOME", Path.home() / ".cursor")).expanduser()
    if not home.is_dir() and not shutil.which("cursor-agent"):
        return False
    with tempfile.TemporaryDirectory(prefix="agile-cursor-build-") as tmp:
        build = Path(tmp) / "marketplace"
        subprocess.run([sys.executable, str(install_dir / "adapters/cursor/build_plugin.py"),
                        "--output", str(build), "--no-zip"], check=True)
        source = build / "plugins" / PLUGIN_NAME
        (source / ".mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
        _replace_owned_bundle(source, home / "plugins" / "local" / PLUGIN_NAME)
    return True


def register_codex_plugin(install_dir: Path) -> bool:
    """Use the native plugin CLI, not a private approximation of its registry."""
    codex = shutil.which("codex")
    if not codex:
        raise ValueError("Codex CLI not found; install Codex before selecting this host.")
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME", home / ".codex")).expanduser()
    codex_home.mkdir(parents=True, exist_ok=True)
    destination = Path(os.environ.get("AGENTS_HOME", home / ".agents")).expanduser() / "plugins" / "agile-backlog-toolkit-codex-marketplace"
    with tempfile.TemporaryDirectory(prefix="agile-codex-build-") as tmp:
        build = Path(tmp) / "marketplace"
        subprocess.run(
            [sys.executable, str(install_dir / "adapters/codex/build_plugin.py"),
             "--output", str(build), "--no-zip"], check=True,
        )
        # The host package's server starts in the project workspace. Use the durable
        # runtime instead of a Claude-only variable or a temporary build location.
        mcp = build / "plugins" / PLUGIN_NAME / ".mcp.json"
        mcp.write_text(json.dumps({"mcpServers": {"agile-backlog-toolkit-orchestrator": {
            "command": sys.executable, "args": ["-m", "orchestrator_core", "mcp"],
            "env": {"PYTHONPATH": str(install_dir.resolve())}
        }}}, indent=2) + "\n", encoding="utf-8")
        refresh_materialized_build_manifest(build, mcp)
        _replace_owned_bundle(build, destination)
    subprocess.run([codex, "plugin", "marketplace", "add", str(destination)], check=True)
    subprocess.run([codex, "plugin", "add", f"{PLUGIN_NAME}@agile-backlog-toolkit-local"], check=True)
    retire_legacy_codex_registration(codex_home / "config.toml")
    return True


def retire_legacy_codex_registration(path: Path) -> None:
    """Disable duplicate old native registrations, retaining caches and user settings."""
    if not path.is_file():
        return
    original = path.read_text(encoding="utf-8")
    config = tomllib.loads(original)
    old_refs = {f"{PLUGIN_NAME}@personal", f"{PLUGIN_NAME}@{MARKETPLACE_NAME}"}
    refs = {ref for ref, entry in config.get("plugins", {}).items()
            if ref in old_refs and entry.get("enabled") is True}
    sections = re.split(r"(?m)(?=^\s*\[)", original)
    for index, section in enumerate(sections):
        match = re.match(r'\s*\[plugins\."([^"]+)"\]', section)
        if match and match.group(1) in refs:
            sections[index] = re.sub(r"(?m)^(\s*enabled\s*=\s*)true\b", r"\g<1>false", section)
    candidate = "".join(sections)
    parsed = tomllib.loads(candidate)
    if any(parsed.get("plugins", {}).get(ref, {}).get("enabled") for ref in refs):
        raise ValueError("Unable to safely retire a duplicate legacy Codex plugin registration.")
    if candidate != original:
        path.write_text(candidate, encoding="utf-8")
    # Old direct orchestrator aliases are identified by their exact Agile runtime paths.
    aliases = {key for key, value in parsed.get("mcp_servers", {}).items()
               if key != MCP_ORCHESTRATOR and _owned_mcp(key, value, "")}
    if aliases:
        retained = [section for section in re.split(r"(?m)(?=^\s*\[)", candidate)
                    if not _mcp_section_key(section) in aliases]
        candidate = "".join(retained)
        actual = tomllib.loads(candidate)
        if actual.get("mcp_servers", {}) != {key: value for key, value in parsed.get("mcp_servers", {}).items() if key not in aliases}:
            raise ValueError("Unable to safely retire duplicate legacy Codex MCP aliases.")
        path.write_text(candidate, encoding="utf-8")


def register_antigravity_plugin(install_dir: Path) -> bool:
    if not (Path.home() / ".gemini").is_dir():
        return False
    proot = plugin_root(install_dir)
    manifest = _load_plugin_manifest(proot)
    version = manifest.get("version", "0.0.0")
    description = manifest.get("description", "")
    author = manifest.get("author", {}).get("name", "local") if isinstance(manifest.get("author"), dict) else "local"
    ok = False

    config_plugins = Path.home() / ".gemini" / "config" / "plugins"
    if config_plugins.is_dir():
        plugin_dir = config_plugins / PLUGIN_NAME
        copy_plugin_bundle(proot, plugin_dir)
        clean_manifest = {k: manifest[k] for k in ("name", "version", "description", "author") if k in manifest}
        (plugin_dir / "plugin.json").write_text(json.dumps(clean_manifest, indent=2) + "\n", encoding="utf-8")
        (plugin_dir / "installed_version.json").write_text(
            json.dumps({"version": version}) + "\n",
            encoding="utf-8",
        )
        ok = True

    ide_plugins = Path.home() / ".gemini" / "antigravity-ide" / "plugins"
    if ide_plugins.is_dir():
        plugin_dir = ide_plugins / f"{author}.{PLUGIN_NAME}.{PLUGIN_NAME}"
        copy_plugin_bundle(proot, plugin_dir)
        (plugin_dir / "plugin.json").write_text(
            json.dumps({"name": PLUGIN_NAME, "description": description, "disabled": False}),
            encoding="utf-8",
        )
        ok = True

    # Antigravity CLI has a separate plugin root from the IDE global root.
    cli_plugins = Path.home() / ".gemini" / "antigravity-cli" / "plugins"
    cli_plugin_dir = cli_plugins / PLUGIN_NAME
    copy_plugin_bundle(proot, cli_plugin_dir)
    cli_plugin_dir.joinpath("plugin.json").write_text(
        json.dumps({"name": PLUGIN_NAME, "description": description}, indent=2) + "\n",
        encoding="utf-8",
    )
    cli_plugin_dir.joinpath("installed_version.json").write_text(
        json.dumps({"version": version}) + "\n",
        encoding="utf-8",
    )
    link_cli_skills(proot, Path.home() / ".gemini" / "antigravity-cli" / "skills")
    ok = True

    return ok


def register_hosts(install_dir: Path, targets: list[str]) -> list[str]:
    registered: list[str] = []
    handlers = {
        "claude": lambda: register_claude_plugin(install_dir),
        "cursor": lambda: register_cursor_plugin(install_dir),
        "codex": lambda: register_codex_plugin(install_dir),
        "antigravity": lambda: register_antigravity_plugin(install_dir),
    }
    labels = {
        "claude": "Claude Code",
        "cursor": "Cursor",
        "codex": "Codex",
        "antigravity": "Antigravity",
    }
    for target in targets:
        handler = handlers.get(target)
        if handler is None:
            continue
        print(f"[*] Registering {labels[target]} …")
        if handler():
            print(f"    ✓ {labels[target]}")
            registered.append(target)
        else:
            raise ValueError(f"{labels[target]} registration failed; select installed hosts.")
    return registered


MCP_ORCHESTRATOR = "agile-backlog-toolkit-orchestrator"
_MCP_JSON_HOSTS = frozenset({"claude", "antigravity"})


def _owned_mcp(key: str, config: dict, previous_provider: str) -> bool:
    if key == MCP_ORCHESTRATOR:
        return config.get("args") == ["-m", "orchestrator_core", "mcp"]
    if key in {"agile-workflow-orchestrator", "orchestrator"}:
        return any(name in json.dumps(config) for name in ("agile-backlog-toolkit", "agile-workflow-marketplace"))
    if key == "linear":
        return previous_provider in {"linear", "both"} and config.get("url") == LINEAR_MCP_URL
    if key == "azure-devops":
        return previous_provider in {"azure", "both"} and any(
            token in json.dumps(config) for token in ("@azure-devops/mcp", "azure-devops-mcp")
        )
    return False


def _owned_entries(existing: dict, previous_provider: str, previous_owned: dict | None) -> dict:
    return {key: value for key, value in existing.items() if
            (_owned_mcp(key, value, previous_provider if previous_owned is None else "")
             or (previous_owned is not None and previous_owned.get(key) == value))}


def _merged_servers(existing: dict, selected: dict, previous_provider: str,
                    previous_owned: dict | None = None) -> tuple[dict, dict]:
    owned = _owned_entries(existing, previous_provider, previous_owned)
    retained = {key: value for key, value in existing.items() if key not in owned}
    for key, value in selected.items():
        if key in retained and retained[key] != value:
            raise ValueError(f"MCP server {key!r} already has an unrelated configuration; preserved it. Rename that server or select a compatible provider, then retry.")
    # Reusing an identical independently configured provider does not make it ours.
    managed = {key: value for key, value in selected.items() if key not in retained}
    return {**retained, **selected}, managed


def merge_json_mcp(path: Path, servers: dict[str, dict], previous_provider: str = "",
                   previous_owned: dict | None = None) -> dict:
    existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    merged, managed = _merged_servers(existing.get("mcpServers", {}), servers, previous_provider, previous_owned)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**existing, "mcpServers": merged}, indent=2) + "\n", encoding="utf-8")
    return managed


def _mcp_section_key(section: str) -> str | None:
    match = re.match(r'\s*\[mcp_servers\.(?:"([^"]+)"|([A-Za-z0-9_-]+))(?:\.|\])', section)
    return (match.group(1) or match.group(2)) if match else None


def wire_codex_mcp(path: Path, selected: dict[str, dict], previous_provider: str,
                   previous_owned: dict | None = None) -> dict:
    """Write native project TOML, leaving other tables and comments untouched."""
    original = path.read_text(encoding="utf-8") if path.is_file() else ""
    existing = tomllib.loads(original).get("mcp_servers", {})
    merged, managed = _merged_servers(existing, selected, previous_provider, previous_owned)
    removed = set(_owned_entries(existing, previous_provider, previous_owned))
    sections = re.split(r"(?m)(?=^\s*\[)", original)
    # Each table, including the env subtable, belongs to exactly one server.
    contents = "".join(section if _mcp_section_key(section) not in removed else
                       "".join(line for line in section.splitlines(keepends=True) if line.lstrip().startswith("#"))
                       for section in sections).rstrip()
    for key, entry in selected.items():
        if key in existing and key not in removed:
            continue
        contents += f'\n\n[mcp_servers."{key}"]\n'
        for field, value in entry.items():
            if field != "env":
                contents += f"{field} = {json.dumps(value)}\n"
        if entry.get("env"):
            contents += f'[mcp_servers."{key}".env]\n'
            contents += "".join(f"{name} = {json.dumps(value)}\n" for name, value in entry["env"].items())
    candidate = contents.strip() + "\n"
    # Parse before replacing, including arbitrary pre-existing user configuration.
    if tomllib.loads(candidate).get("mcp_servers", {}) != merged:
        raise ValueError(f"Could not safely update native Codex MCP configuration: {path}")
    if candidate.strip() or path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(candidate, encoding="utf-8")
    return managed


def resolve_tool_paths(*names: str) -> dict[str, str]:
    """Resolve executables to absolute paths (via PATH lookup)."""
    required = names or ("python3", "npx")
    resolved: dict[str, str] = {}
    missing: list[str] = []
    for name in required:
        path = shutil.which(name)
        if path:
            resolved[name] = path
        else:
            missing.append(name)
    if missing:
        raise ValueError(
            "Required executable(s) not found on PATH: "
            + ", ".join(missing)
            + ". Install them and retry."
        )
    return resolved


AZURE_MCP_PACKAGE = "@azure-devops/mcp@2.7.0"
AZURE_MCP_HOME = Path.home() / ".local" / "share" / "azure-devops-mcp"
AZURE_MCP_ENTRYPOINT = AZURE_MCP_HOME / "node_modules" / "@azure-devops" / "mcp" / "dist" / "index.js"


def azure_mcp_entrypoint() -> Path | None:
    """The pinned MCP entrypoint, when it has been installed."""
    return AZURE_MCP_ENTRYPOINT if AZURE_MCP_ENTRYPOINT.is_file() else None


def ensure_azure_mcp_installed(*, npm_path: str | None, quiet: bool = False) -> Path | None:
    """Install the Azure DevOps MCP server to a fixed location, best effort.

    Launching a pinned `node <path>` beats `npx` twice over: npx re-resolves the package on
    every start, and it is the piece that breaks when a host leaks a truncated PATH into
    stdio servers. Failure here is not fatal -- the caller falls back to npx.
    """
    existing = azure_mcp_entrypoint()
    if existing:
        return existing
    if not npm_path:
        return None

    AZURE_MCP_HOME.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [npm_path, "install", "--prefix", str(AZURE_MCP_HOME), AZURE_MCP_PACKAGE],
            check=True,
            capture_output=True,
            timeout=300,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        if not quiet:
            print(f"    ! could not pre-install {AZURE_MCP_PACKAGE} ({exc.__class__.__name__}); using npx")
        return None
    return azure_mcp_entrypoint()


def azure_mcp_launch(
    *,
    azure_org: str,
    node_path: str | None,
    npx_path: str,
    entrypoint: Path | None,
) -> tuple[str, list[str]]:
    """Command and args for launching the Azure DevOps MCP server.

    Prefers the pinned entrypoint; falls back to npx when it is unavailable.
    """
    if entrypoint and node_path:
        return node_path, [str(entrypoint), azure_org]
    return npx_path, ["-y", AZURE_MCP_PACKAGE, azure_org]


def write_cursor_azure_wrapper(
    project_dir: Path,
    *,
    azure_org: str,
    npx_path: str,
    node_path: str | None = None,
    entrypoint: Path | None = None,
) -> Path:
    """Project-local wrapper so Cursor stdio MCP gets a sane PATH (no bare `npx`).

    Uses the pinned entrypoint when one exists, for the same reason the Claude wiring does.
    """
    bin_dir = project_dir / ".cursor" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "azure-devops-mcp.sh"
    env_script = Path.home() / ".local" / "bin" / "cursor-mcp" / "cursor-mcp-env.sh"
    env_block = (
        f'source "{env_script}"\n'
        if env_script.is_file()
        else "unset ELECTRON_RUN_AS_NODE\n"
    )
    command, args = azure_mcp_launch(
        azure_org=azure_org, node_path=node_path, npx_path=npx_path, entrypoint=entrypoint
    )
    quoted = " ".join(shlex.quote(arg) for arg in args)
    script.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f"{env_block}"
        f'exec "{command}" {quoted} "$@"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _mcp_server_payloads(
    *,
    proot: Path,
    project_dir: Path,
    azure_org: str | None,
    tool_paths: dict[str, str],
    enable_azure: bool,
    enable_linear: bool,
    cursor_azure_wrapper: Path | None = None,
) -> tuple[dict[str, dict], dict[str, dict]]:
    python3 = tool_paths["python3"]
    # No artifacts location here: the plugin resolves that from .agile-backlog-toolkit/config.json
    # at runtime, and has no default to inject.
    orchestrator_env = {
        "PYTHONPATH": str(proot),
        "CODEX_PROJECT_ROOT": str(project_dir.resolve()),
    }
    claude_servers: dict[str, dict] = {
        "agile-backlog-toolkit-orchestrator": {
            "command": python3,
            "args": ["-m", "orchestrator_core", "mcp"],
            "env": orchestrator_env,
        },
    }
    cursor_servers: dict[str, dict] = {
        "agile-backlog-toolkit-orchestrator": {
            "type": "stdio",
            "command": python3,
            "args": ["-m", "orchestrator_core", "mcp"],
            "env": orchestrator_env,
        },
    }
    if enable_azure and azure_org:
        npx = tool_paths["npx"]
        node_path = tool_paths.get("node") or shutil.which("node")
        azure_cmd, azure_cmd_args = azure_mcp_launch(
            azure_org=azure_org,
            node_path=node_path,
            npx_path=npx,
            entrypoint=azure_mcp_entrypoint(),
        )
        claude_servers["azure-devops"] = {"command": azure_cmd, "args": azure_cmd_args}
        cursor_servers["azure-devops"] = {
            "type": "stdio",
            "command": str(cursor_azure_wrapper) if cursor_azure_wrapper else azure_cmd,
            "args": [] if cursor_azure_wrapper else list(azure_cmd_args),
            "env": {},
        }
    if enable_linear:
        linear = {"url": LINEAR_MCP_URL}
        claude_servers["linear"] = linear
        cursor_servers["linear"] = {"type": "http", **linear}
    return claude_servers, cursor_servers


def wire_project_mcp(
    project_dir: Path,
    *,
    install_dir: Path,
    azure_org: str | None,
    targets: list[str],
    enable_azure: bool,
    enable_linear: bool = False,
) -> dict:
    manifest_path = project_dir / ".agile-backlog-toolkit.install.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    previous_provider = previous.get("provider_mode", "")
    previous_hosts = previous.get("hosts", [])
    previous_bindings = previous.get("mcp_bindings")
    bindings = {}
    def record_for(relative: str) -> dict | None:
        return previous_bindings.get(relative, {}) if previous_bindings is not None else None
    proot = plugin_root(install_dir).resolve()
    required_tools = ("python3", "npx") if enable_azure else ("python3",)
    tool_paths = resolve_tool_paths(*required_tools)
    node_path = shutil.which("node")
    entrypoint = None
    if enable_azure and azure_org:
        entrypoint = ensure_azure_mcp_installed(npm_path=shutil.which("npm"))
        if entrypoint:
            print(f"    ✓ Azure DevOps MCP pinned at {entrypoint}")
    else:
        print("    ↷ Azure MCP skipped (provider not selected)")
    cursor_wrapper: Path | None = None
    if enable_azure and azure_org and "cursor" in targets:
        cursor_wrapper = write_cursor_azure_wrapper(
            project_dir,
            azure_org=azure_org,
            npx_path=tool_paths["npx"],
            node_path=node_path,
            entrypoint=entrypoint,
        )
    claude_servers, cursor_servers = _mcp_server_payloads(
        proot=proot,
        project_dir=project_dir,
        azure_org=azure_org,
        tool_paths=tool_paths,
        enable_azure=enable_azure,
        enable_linear=enable_linear,
        cursor_azure_wrapper=cursor_wrapper,
    )

    if _MCP_JSON_HOSTS.intersection(targets):
        bindings[".mcp.json"] = merge_json_mcp(project_dir / ".mcp.json", claude_servers, previous_provider, record_for(".mcp.json"))
        print("    ✓ project .mcp.json")
    elif (project_dir / ".mcp.json").is_file() and set(previous_hosts) & {"claude", "codex", "antigravity"}:
        bindings[".mcp.json"] = merge_json_mcp(project_dir / ".mcp.json", {}, previous_provider, record_for(".mcp.json"))

    if "codex" in targets:
        # The canonical plugin and project server share a name; Codex uses the
        # trusted project binding when available, with one visible server.
        native = claude_servers[MCP_ORCHESTRATOR]
        codex_executable = shutil.which("codex")
        codex_servers = {**claude_servers, MCP_ORCHESTRATOR: {
            **native,
            "tool_timeout_sec": 1800,
            "env": {**native["env"], "AGILE_NATIVE_HOST": "codex",
                    **({"AGILE_CODEX_EXECUTABLE": str(Path(codex_executable).absolute())} if codex_executable else {})},
        }}
        bindings[".codex/config.toml"] = wire_codex_mcp(project_dir / ".codex/config.toml", codex_servers, previous_provider, record_for(".codex/config.toml"))
        print("    ✓ native Codex project MCP (one orchestrator, selected providers)")
    elif "codex" in previous_hosts and (project_dir / ".codex/config.toml").is_file():
        bindings[".codex/config.toml"] = wire_codex_mcp(project_dir / ".codex/config.toml", {}, previous_provider, record_for(".codex/config.toml"))

    if "cursor" in targets:
        bindings[".cursor/mcp.json"] = merge_json_mcp(project_dir / ".cursor/mcp.json", cursor_servers, previous_provider, record_for(".cursor/mcp.json"))
        print("    ✓ project .cursor/mcp.json")
        if cursor_wrapper:
            print("    ✓ project .cursor/bin/azure-devops-mcp.sh")
    elif "cursor" in previous_hosts and (project_dir / ".cursor" / "mcp.json").is_file():
        bindings[".cursor/mcp.json"] = merge_json_mcp(project_dir / ".cursor/mcp.json", {}, previous_provider, record_for(".cursor/mcp.json"))
    return bindings


def install_cli(install_dir: Path) -> Path:
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "agile-backlog-toolkit"
    proot = plugin_root(install_dir).resolve()
    python3 = resolve_tool_paths("python3")["python3"]
    script = f"""#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH={shlex.quote(str(proot))}${{PYTHONPATH:+:$PYTHONPATH}}
exec {shlex.quote(python3)} -m orchestrator_core "$@"
"""
    if target.is_symlink() or (target.exists() and "orchestrator_core" not in target.read_text(encoding="utf-8", errors="replace")):
        raise ValueError(f"Refusing to overwrite existing unrelated CLI launcher: {target}")
    target.write_text(script, encoding="utf-8")
    target.chmod(0o755)
    return target


def scaffold_project(project_dir: Path) -> None:
    """Create only what the plugin owns.

    The installer never creates a directory structure for the user's artifacts. Where those
    go is the user's decision, captured as `artifacts_path` and asked for on first use.
    """
    mailbox = project_dir / ".agentic" / "workflow_prompts"
    mailbox.mkdir(parents=True, exist_ok=True)
    gitkeep = mailbox / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.write_text("", encoding="utf-8")
    (project_dir / ".agile-backlog-toolkit").mkdir(parents=True, exist_ok=True)


def write_install_manifest(
    project_dir: Path,
    *,
    install_dir: Path,
    provider_mode: str,
    azure_org: str | None,
    version: str,
    hosts: list[str],
    mcp_bindings: dict | None = None,
) -> Path:
    path = project_dir / ".agile-backlog-toolkit.install.json"
    payload = {
        "marketplace": MARKETPLACE_NAME,
        "plugin": PLUGIN_NAME,
        "version": version,
        "provider_mode": provider_mode,
        "install_dir": str(install_dir.resolve()),
        "hosts": hosts,
        "installed_at": _now_iso(),
        "mcp_bindings": mcp_bindings or {},
    }
    if azure_org:
        payload["azure_devops_org"] = azure_org
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def write_project_config(
    project_dir: Path,
    *,
    provider_mode: str,
    azure_org: str | None,
    azure_project: str | None,
    azure_team: str | None,
    azure_process: str | None,
    linear_team: str | None = None,
    artifacts_path: str | None = None,
) -> Path:
    """Write `.agile-backlog-toolkit/config.json`, the runtime config skills and the CLI read.

    Only the org is required here. Project, team, and process may be filled in later by the
    skill that first needs them -- see `orchestrator_core/project_config.py`.
    """
    path = project_dir / ".agile-backlog-toolkit" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    existing: dict = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            existing = {}

    existing["provider_mode"] = provider_mode

    if azure_org:
        azure = existing.get("azure") if isinstance(existing.get("azure"), dict) else {}
        azure["org"] = azure_org
        for key, value in (("project", azure_project), ("team", azure_team), ("process", azure_process)):
            if value:
                azure[key] = value
        existing["azure"] = azure
    elif "azure" in existing and not isinstance(existing.get("azure"), dict):
        existing.pop("azure", None)

    if linear_team:
        linear = existing.get("linear") if isinstance(existing.get("linear"), dict) else {}
        linear["team"] = linear_team
        existing["linear"] = linear

    if artifacts_path:
        existing["artifacts_path"] = artifacts_path
    path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return path


def validate_azure_org(org: str) -> str:
    org = org.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", org):
        raise ValueError("Azure DevOps org must be a single alphanumeric slug (hyphens and underscores allowed).")
    return org


def run_install(
    *,
    source_root: Path,
    install_dir: Path,
    project_dir: Path,
    provider_mode: str,
    azure_org: str | None,
    targets: list[str],
    artifacts_path: str | None = None,
    azure_project: str | None = None,
    azure_team: str | None = None,
    azure_process: str | None = None,
    linear_team: str | None = None,
    skip_copy: bool = False,
) -> int:
    print(f"\n[*] Installing marketplace → {install_dir}")
    if not skip_copy:
        install_marketplace(source_root, install_dir)

    version = plugin_version(install_dir)
    print(f"[*] Plugin version: {version}")
    print(f"[*] Agent targets: {', '.join(targets)}")

    hosts = register_hosts(install_dir, targets)

    print(f"[*] Wiring MCP servers for {project_dir} …")
    bindings = wire_project_mcp(
        project_dir,
        install_dir=install_dir,
        azure_org=azure_org,
        targets=targets,
        enable_azure=provider_mode in {"azure", "both"},
        enable_linear=provider_mode in {"linear", "both"},
    )

    cli_path = install_cli(install_dir)
    print(f"[*] CLI installed → {cli_path}")

    print("[*] Scaffolding project workspace …")
    scaffold_project(project_dir)
    print("    ✓ .agentic/workflow_prompts/")
    print("    ✓ .agile-backlog-toolkit/")

    manifest = write_install_manifest(
        project_dir,
        install_dir=install_dir,
        provider_mode=provider_mode,
        azure_org=azure_org,
        version=version,
        hosts=hosts,
        mcp_bindings=bindings,
    )
    print(f"[*] Install manifest → {manifest}")

    config = write_project_config(
        project_dir,
        provider_mode=provider_mode,
        azure_org=azure_org,
        azure_project=azure_project,
        azure_team=azure_team,
        azure_process=azure_process,
        linear_team=linear_team,
        artifacts_path=artifacts_path,
    )
    print(f"[*] Project config → {config}")
    if provider_mode in {"azure", "both"} and not azure_project:
        print("    (project/team unset — the first skill that needs them will ask and save)")

    print("\n========================================")
    print(" Installation complete")
    print("========================================")
    print(f"  Marketplace : {install_dir}")
    print(f"  Project     : {project_dir}")
    print(f"  Provider    : {provider_mode}")
    print(f"  Azure org   : {azure_org or '(unset)'}")
    print(f"  Artifacts   : {artifacts_path or '(unset — asked on first use)'}")
    print(f"  Hosts       : {', '.join(hosts) if hosts else '(none)'}")
    print(f"  CLI         : {cli_path}")
    if str(cli_path.parent) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"    Add {cli_path.parent} to PATH to invoke the CLI by name.")
    print("\nNext steps:")
    print("  1. Restart your agent host(s) and trust the project if the host requests it.")
    print("  2. Run: agile-backlog-toolkit config --show")
    if provider_mode != "local":
        print("  3. Authenticate the selected provider in your host; provider credentials were not verified.")

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install and wire agile-backlog-toolkit (plugin + orchestrator + MCP).",
    )
    parser.add_argument(
        "--install-dir",
        default=None,
        help=f"Marketplace install location (first install default: {INSTALL_DIR}; existing choice retained)",
    )
    parser.add_argument("--project-dir", help="Project directory to wire (default: prompt or cwd)")
    parser.add_argument("--azure-org", help="Azure DevOps organization slug")
    parser.add_argument(
        "--provider",
        choices=("local", "azure", "linear", "both"),
        help="Integration mode to wire. Existing project choice is retained; defaults to local.",
    )
    parser.add_argument(
        "--azure-project",
        help="Azure DevOps project name. Optional -- skills discover and save it on first use.",
    )
    parser.add_argument(
        "--azure-team",
        help="Azure DevOps team name, needed for sprint capacity. Optional; discovered on first use.",
    )
    parser.add_argument(
        "--azure-process",
        choices=("agile", "scrum", "cmmi"),
        help="Azure process template. Decides whether Original Estimate exists. Optional.",
    )
    parser.add_argument(
        "--linear-team",
        help="Linear team slug or identifier to record in the install manifest and config.",
    )
    parser.add_argument(
        "--artifacts-path",
        help="Where local artifacts should be written. "
        "Defaults to AI_Codex on first install; existing project choices are retained.",
    )
    parser.add_argument(
        "--target",
        default=None,
        help=f"Comma-separated hosts to register: {', '.join(ALL_TARGETS)}, or all-agents (default)",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Non-interactive; fail if required values are missing",
    )
    parser.add_argument(
        "--from-source",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    source_root = Path(__file__).resolve().parent.parent
    project_dir = Path(args.project_dir).expanduser().resolve() if args.project_dir else Path.cwd().resolve()
    print("=== Agile Backlog Toolkit | full stack ===")
    try:
        if not args.yes and not args.project_dir:
            project_dir = Path(_prompt("Project directory", str(project_dir))).expanduser().resolve()
        if not project_dir.is_dir() or project_dir == source_root:
            raise ValueError("Specify an existing application project directory with --project-dir.")
        config_path = project_dir / ".agile-backlog-toolkit/config.json"
        manifest_path = project_dir / ".agile-backlog-toolkit.install.json"
        existing = json.loads(config_path.read_text()) if config_path.is_file() else {}
        prior = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
        install_dir = source_root if args.from_source else Path(args.install_dir or prior.get("install_dir") or INSTALL_DIR).expanduser().resolve()
        if not args.from_source and (
            install_dir == project_dir or install_dir in project_dir.parents or project_dir in install_dir.parents
            or install_dir in source_root.parents or source_root in install_dir.parents
        ):
            raise ValueError("Install location must be separate from the project and source checkout.")
        default_targets = ",".join(prior.get("hosts", [])) or ",".join(detect_hosts()) or "all-agents"
        targets = parse_targets(args.target or (default_targets if args.yes else _prompt("Agent hosts (comma separated)", default_targets)), non_interactive=args.yes)
        default_provider = ("azure" if args.azure_org else "linear" if args.linear_team else existing.get("provider_mode", "local"))
        provider_mode = args.provider or (default_provider if args.yes else _prompt("Tracker (local, azure, linear, or both)", default_provider))
        if provider_mode not in {"local", "azure", "linear", "both"}:
            raise ValueError("Tracker must be local, azure, linear, or both.")
        azure_org = None
        if provider_mode in {"azure", "both"}:
            saved_org = args.azure_org or (existing.get("azure") or {}).get("org")
            if not saved_org and args.yes:
                raise ValueError("--azure-org is required when selecting Azure for the first time.")
            azure_org = validate_azure_org(saved_org or _prompt("Azure DevOps organization slug"))
        artifacts_path = args.artifacts_path or existing.get("artifacts_path") or "AI_Codex"
        if not args.yes and not args.artifacts_path:
            artifacts_path = _prompt("Local artifacts path", artifacts_path)
        for host in targets:
            if host in {"codex", "claude"} and not shutil.which(host):
                raise ValueError(f"{host} CLI is required for native plugin registration.")
        print(f"Project: {project_dir}\nHosts: {', '.join(targets)}\nTracker: {provider_mode}\nArtifacts: {artifacts_path}\nRuntime: {install_dir}")
        if not args.yes and not _yes_no("Install or update the full stack?", default=True):
            print("Installation cancelled; nothing changed.")
            return 0
        with tempfile.TemporaryDirectory(prefix="agile-backlog-toolkit-stage-") as tmp:
            staged = Path(tmp) / "package"
            shutil.copytree(source_root, staged, ignore=_COPY_IGNORE)
            errors = validate_source_package(staged)
            if errors:
                raise ValueError("; ".join(errors))
            return run_install(
                source_root=source_root if args.from_source else staged,
                install_dir=install_dir, project_dir=project_dir, provider_mode=provider_mode,
                azure_org=azure_org, artifacts_path=artifacts_path, targets=targets,
                azure_project=args.azure_project, azure_team=args.azure_team,
                azure_process=args.azure_process, linear_team=args.linear_team,
                skip_copy=args.from_source or install_dir == source_root,
            )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"error: installation did not complete: {exc}\nCorrect the error and rerun install.sh. Project work files were not removed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
