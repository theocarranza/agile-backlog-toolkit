# Native refinement worker execution

## Qualification basis

The disposable Codex Desktop canary passed: one parent MCP tool call launched a separate signed-in Codex App Server, explicitly invoked one installed skill, verified its proposal, elicited a native user decision, resumed the same worker, and verified the selected result. The existing Desktop daemon proxy did not answer the initial handshake; the separate App Server is the proven transport. Claude is not yet qualified. Do not substitute a different host or a prompt-only handoff while claiming deterministic execution.

## Design

```text
refine-backlog entry skill -> MCP refinement tool -> artifact inspector
                                          | next native action
                                          v
                              exact skill worker (propose)
                                          | typed proposal
                              native contract verification
                                          | substantive decision, once
                              host-native MCP elicitation
                                          | exact choice
                              native local writer (persist)
                                          | actual paths
                              native inspector/read-back
                                          | next / complete / failure
```

- Core: existing artifact inspector selects the next operation from actual documents. The existing ABT orchestrator owns dispatch and completion; a worker owns all native content authoring. No extra persistent workflow ledger, no second tracker, no domain decisions in UPF.
- Host adapter: Codex App Server proper skill input + structured result, not a text-only prompt. App Server client is injected behind a host-independent worker interface. No credentials or API keys created by the plugin.
- MCP interaction: one server-side operation, explicit host elicitation when a material decision is needed. Stop with an actionable failure if the client lacks elicitation support. Preserve approval of exact output references; do not approve a different scope or overwrite existing accepted items.
- Proposal: read-only worker turns for generative proposals. Breakdown first produces a draft plan, which is saved according to the native plan contract and reread before the worker proposes Tasks. The same shared role validation applies to proposals and actual Task sets, so missing Breakdown cannot reach the choice.
- Persistence: the read-only native worker produces exact Markdown bytes; a scoped native filesystem writer applies only those approved bytes, without another generative write turn. Restrict to the configured local artifacts and exact proposed scope. Verify actual results by rereading files and running the existing inspector/validator; an instructions-only or claimed completion result never advances a stage. On unchanged progress, failure, cancellation or conflict, give specific recovery action. Existing artifacts retain source, identity, relationships and accepted selection; re-inspection is read-only and recovery uses them.
- Standalone skills remain usable in their existing hosts and providers. Native controlled refinement must not silently fall back to an instruction-only success for unsupported transports/destinations. Remote publication and unsupported host adapters require their own qualification before claiming supported behavior.

## Verification

1. Exact native skill invocation with structured response; negative instruction-only and malformed responses.
2. Saved, covered, Story-linked plan precedes complete native Task proposal; invalid/missing operational role rejected before user interaction, no Task writes.
3. One decision for each material scope; cancel and stale proposal do not persist. Verify actual readback and reject no progress.
4. Idea and artifact entry through the actual controller with a scripted worker; include raw and enriched Story/Feature, partial/complete set, and negative paths.
5. Test packaged MCP server with real Desktop installed build, then actual full Breakdown and refinement flow. Mock results do not qualify live model behavior. Qualify Claude independently before promising parity.

## Cloud candidate qualification (2026-12-30)

Baseline: ABT 0.14.0, commit `bd19e323d4283e422f821f4e511b175198629783`. Candidate branch: `feature/native-worker-execution`. No UPF, CWP, product application, live fixture, upstream release or external tracker changes.

| Gate | Result |
| --- | --- |
| Desktop native skill and single-choice canary | Previously passed on actual signed-in Codex; one MCP operation, one native worker and verified result. |
| Full cloud regression | 504 discovered: 503 passed, one live Azure test skipped. Three additional adapter packaging tests passed; static validation and Git diff check passed. |
| Native controller scenarios | Passed with scripted native skill outputs: idea, raw/refined Story and Feature, Epic, partial/complete, lost response, exact selections, omissions, cancellation, stale/out-of-scope or invalid proposals. |
| Missing Breakdown recurrence | First proposal rejected before user interaction; repair requested from its native worker; repaired proposal selected once; no premature Task writes. Bounded unrepaired failure remains actionable. |
| MCP/App Server wire | Passed against a deterministic fake host executable: actual JSON-RPC exchange, exact skill path and structured schema, same worker thread, native form request, stale response ignored, approval and decline outcomes, unsupported protocol/capability rejected before model dispatch. Not a live model or renderer test. |
| Native installer and package | Installer integration verifies a single native MCP registration, exact worker executable configuration, installed skill discovery, and worker/contract resources. Package smoke verifies runtime resources. |
| Cloud live model | Blocked before initialization: the signed-in cloud Codex 0.172.0-alpha.2 could not open its native SQLite state database under the restricted home. A new isolated writable Codex home is not signed in. No model result or native form interaction was obtained. |
| Desktop native multi-select, complete packaged live model flow, Claude and remote providers | Not yet qualified. These are release gates, not implicit passes. |

The next live qualification must run from a freshly installed candidate using a signed-in desktop with native MCP 2025-11-25 form support. Start with an enriched Story and check that all default roles are presented in one native selection, then exercise idea and draft entry. Test the real model's artifacts and the multi-select UI, not merely the transport. No release should be represented as qualified from the scripted tests alone.
