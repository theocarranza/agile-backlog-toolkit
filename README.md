# Agile Backlog Toolkit

Turn ideas, designs, and existing work items into a clear, tested backlog.

Agile Backlog Toolkit helps an AI coding agent prepare the work before implementation. It proposes a proportionate hierarchy, enriches the work items, breaks Stories into Tasks, estimates effort, and checks the resulting artifacts. It does not implement application code.

You can keep the work items as Markdown files in your project. Azure DevOps and Linear are supported by the provider-aware skills; a remote tracker is not required.

## How it works

```mermaid
flowchart TD
    A[Idea, design or work item] --> B[Inspect the existing artifacts]
    B --> C{What is unfinished?}
    C -->|Idea| D[Generate work item]
    C -->|Draft| E[Enrich in place]
    C -->|Parent without completed breakdown| F[Decompose when needed]
    C -->|Refined Story| G[Plan and select Tasks]
    C -->|Raw Tasks| H[Enrich existing Tasks]
    C -->|Complete backlog| I[Validate and return artifacts]
    D --> B
    E --> B
    F --> B
    G --> B
    H --> B
```

Start wherever the work is today. A small change can be one standalone Story. Larger work may need Features or an Epic.

When the agent resumes from an existing artifact, it inspects the actual Markdown and related documents. It does not create a new copy of every work item or depend on a separate workflow checkpoint.

## Install

Use the single installer. It installs the complete stack for your selected hosts: the plugin and its skills, CLI, Python orchestrator, MCP registration, project configuration, and project mailbox.

Requirements: Python 3.12 or newer, Git, and an installed supported host. Azure DevOps integration also needs the Node.js/npm tooling. Local mode does not need Azure or Linear.

From the project where you want to use Agile:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/theocarranza/agile-backlog-toolkit/main/install.sh)
```

The installer asks for missing choices, including the host, provider and local artifact directory. Use the same installer for updates; it retains the previous project choices unless you change them.

For unattended setup, pass those choices as parameters:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/theocarranza/agile-backlog-toolkit/main/install.sh) \
  --yes --project-dir . --target codex --provider local --artifacts-path AI_Codex
```

If you already have the repository, run the same `install.sh` from its checkout with the same parameters. For a pinned release, use its Git ref in the URL and pass `--ref <ref>`.

Supported host targets: `codex`, `claude`, `cursor`, `antigravity` (comma-separated for multiple hosts). Select `local`, `azure`, `linear` or `both` as the provider. Provider-specific parameters are available through `install.sh --help`.

Start a fresh agent session after installation. There is no separate full-stack or MCP installation step.

## Use it

In Codex, invoke the entry skill:

```text
$agile-backlog-toolkit:refine-backlog backlog/DAY-001-task-counts.md
```

Or ask in natural language: **“Use refine-backlog on this idea: show both active and completed task counts.”**

The controlled full refinement flow currently requires the Codex host, signed-in Codex CLI, native MCP form capability, and the local artifact destination. Other installed hosts and remote providers can use the individual native skills; controlled execution must report unsupported capabilities instead of claiming completion. See [native worker execution](docs/native-worker-execution.md).

### Example: show both task counts

1. The agent examines the idea and proposes one appropriately sized Story.
2. You review the proposed scope and approve the local work.
3. The agent enriches the Story, creates its plan, proposes Tasks, and continues through the selected, approved Task set.
4. The agent enriches each selected Task in its existing file, checks the backlog, and returns the artifacts.

The agent asks for genuine decisions, not for the next skill name. An accepted in-place refinement is not a new approval request for each mechanical file transformation. Changes to scope or destination still require a new decision.

The result might look like:

```text
AI_Codex/
├── Specs/
│   └── show-task-counts-spec.md
├── Implementation_Plans/
│   └── YYYY-MM-DD-show-task-counts.md
└── Tickets/Ready/
    ├── story-show-task-counts.md
    ├── task-deliver-task-counts.md
    ├── task-staging.md
    ├── task-review.md
    └── task-breakdown.md
```

The exact hierarchy and Task list are proportional to the work. The Story and Tasks contain their own descriptions, observable acceptance criteria, and relationships. Enrichment retains Original Description rather than creating another work-item file.

The plan is a breakdown document, not a substitute for your implementation workflow's engineering plan or code review. The local refinement handoff returns the exact artifacts, not published tracker IDs.

### Start from any existing stage

Re-use the same entry skill with the relevant artifact:

| Starting point | What Agile does first |
| --- | --- |
| Idea or design | Generate a work item |
| Raw Feature or Story | Enrich it in the same file |
| Enriched Feature | Decompose into the required Stories |
| Enriched Story | Prepare or reconcile its plan and Tasks |
| Existing incomplete Task set | Refine the unfinished Tasks; reuse existing files |
| Complete backlog | Validate and return the existing artifacts |

A local Story needs no invented Feature parent. A Task must have a verifiable Story parent.

For a provider ID or URL, resolve it with the selected native provider and use its actual local artifact. Do not generate a second work item. The automatic artifact-driven inspection operates on the local artifact store; provider-specific publication is distinct from local refinement.

## Focused skills

You can also call the relevant native skill directly:

| Skill | Purpose |
| --- | --- |
| `refine-backlog` | Complete the refinement workflow from the actual artifacts |
| `generate-work-item` | Create a raw work-item draft and reference specification |
| `enrich-work-item` | Enrich an existing work item in its canonical format |
| `decompose-backlog` | Derive proportionate child Stories under a Feature |
| `split-story` | Split an oversized Story |
| `generate-breakdown-work-items` | Create a plan and selected raw child Tasks |
| `validate-artifact` | Run rule-based artifact checks |
| `auto-fix-artifact` | Resolve identified validation defects |
| `amend-workitems` | Apply approved changes to a related backlog tree |
| `generate-plain-language-documentation` | Improve clarity of user-facing text |

`generate-breakdown-work-items` generates raw Task drafts. The full refinement workflow enriches and validates them before returning the completed backlog.

## Inspect and validate without editing

The installed CLI can inspect an existing project artifact and report the next native operation, a complete backlog, or a specific blocker:

```bash
agile-backlog-toolkit inspect-artifact --source AI_Codex/Tickets/Ready/story-show-task-counts.md
```

Run the artifact validator separately:

```bash
agile-backlog-toolkit validate --file AI_Codex/Tickets/Ready/story-show-task-counts.md
```

Validation checks the artifact's own contract. The inspection tool determines what still needs refinement; a valid raw draft does not mean refinement is complete.

See the selected project configuration with:

```bash
agile-backlog-toolkit config --show
```

## Reference and development

- [Native skill runtime and quality gates](docs/orchestrator.md)
- [Work-item format](references/ticket-structure.md)
- [Estimation and capacity](references/estimation.md)
- [Tracker and local provider contracts](common/providers.md)
- [Project configuration](references/project-config.md)

See [CHANGELOG.md](CHANGELOG.md) for releases and [CONTRIBUTING.md](CONTRIBUTING.md) for development.

Licensed under [MIT](LICENSE).
