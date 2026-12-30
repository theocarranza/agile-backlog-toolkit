# Contributing

## Versioning

Keep these in lockstep when you cut a release:

1. Root `VERSION`
2. `.plugin/plugin.json` `version`
3. `.cursor-plugin/plugin.json` and marketplace `version`
4. `.claude-plugin/plugin.json` and marketplace `version`
5. `.agents/plugins/marketplace.json` plugin `version`
6. `adapters/*/plugin.template.json` `name` / `version`
7. `CHANGELOG.md` entry

`scripts/validate.sh` fails if they drift.

Do **not** add `.codex-plugin/` — Codex uses `.agents/plugins/marketplace.json`.

## Skill frontmatter

Portable Agent Skills frontmatter only:

- `name`
- `description`
- `license`

No host fields (`allowed-tools`, `metadata`, `compatibility`, model/UI keys) in `SKILL.md`.

## Do not hand-edit `dist/`

Marketplace trees and zips under `dist/` are generated. Run:

```bash
python3 adapters/cursor/build_plugin.py
# or
./scripts/build_all.sh
```

## Qualify the refinement journey on the installed host

`test/test_refinement_driver.py` drives the actual inspector against disposable
artifacts with deterministic fixture workers. It covers entry routing, identity,
hierarchy, coverage, incomplete output and recovery. It does not run an LLM.

For an authenticated Codex host, run the installed-host qualification separately:

```bash
python3 test/qualify_refinement.py --work-dir /tmp/agile-refinement-qualification --trust-fixtures
```

This uses the standard full-stack installer for new disposable fixture directories
and registers the candidate in the host's normal project/plugin setup. The work
directory must not already exist. `--trust-fixtures` explicitly trusts only those
new projects; omit it if trust has already been arranged. A signed-in Codex CLI
and available model quota are required. The runner starts at an idea, raw Story,
raw Feature, refined Story, refined Feature, refined Epic, partial Tasks,
complete backlog and a coverage gap; use `--case` to select a subset. It supplies only the entry skill and approved
local scope, never the sequence of next skills. It checks observable driver use,
native validation, preservation of already accepted artifacts and stable repeat
inspection. See `results.json` and per-case evidence logs in the work directory.

An installer or MCP-discovery pass alone is not an authenticated model run.
Report unavailable host execution or quota as a blocker, not a passing test.

## Validation

```bash
./scripts/validate.sh
python3 -m unittest discover -s adapters/tests -v
PYTHONPATH=. python3 -m pytest test/ -q
./scripts/build_all.sh
```
