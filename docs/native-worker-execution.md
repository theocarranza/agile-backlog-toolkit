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

## Installed-host qualification for 0.15.0 (2026-12-30)

The cloud candidate was transferred intact to the signed-in local Codex host. Qualification used isolated fresh projects and installer homes; the original live fixture, its installed plugins and product code were not changed. Actual Codex 0.179.0 App Server workers generated the Markdown; a disposable synthetic MCP client answered only the fixture's approvals.

| Entry or recovery case | Outcome | Work items | Plans | Material decisions in passing run |
| --- | --- | ---: | ---: | ---: |
| Inline idea | Complete | 6 | 1 | 2 |
| Backlog Markdown idea | Complete | 6 | 1 | 2 |
| Raw Story | Complete | 6 | 1 | 2 |
| Refined Story | Complete | 6 | 1 | 1 |
| Raw Feature | Complete | 7 | 1 | 3 |
| Refined Feature (coverage recovery) | Complete | 7 | 1 | 1 |
| Refined Epic | Complete | 9 | 1 | 3 |
| Partial Tasks | Complete | 5 | 1 | 0 |
| Coverage gap | Complete | 5 | 1 | 0 |
| Already complete | Complete | 5 | 1 | 0 |

Every passing entry returned `complete` on separate inspection; a second invocation returned `complete` with zero choices and identical artifact hashes.

The live trials found three issues that mocks had not exercised:

1. A genuine native Task proposal omitted `provider`. The proposal was rejected before selection or persistence; the worker contract now states the exact required native fields and bounded correction returns the specific validation failure.
2. A genuine child Feature used partially enriched headings that failed the native validator; a separate Feature coverage repair omitted its unchanged parent. The controller now retries the actual validation failure before approval and permits coverage-only edits to already selected children without rewriting the parent. Both exact fixtures recovered.
3. Codex advertises its modern discovery/form capability but falls back to the MCP 2025-06-18 initialize handshake. The typed form adapter now recognizes the observed modern discovery and extension declarations; clients without modern form capability remain blocked. The titled multi-select items conform to the native typed schema.

Final desktop regression: 509 tests discovered (508 passed, one live Azure test skipped); three adapter packaging tests passed; static validation passed. The optional repeatable actual-host diagnostic is `python3.12 test/qualify_native_mcp.py --work-dir <new-directory>`. It is explicitly not a visual Desktop renderer test and is not run by default in CI.

The controlled local Codex journey is the qualified release scope. Standalone skills remain available for other hosts and providers. Claude and remote tracker writes are not claimed as live-qualified.

### Actual native host form round trip

A separate signed-in Codex 0.179.0 App Server **parent** invoked the installed ABT MCP tool once, launching the actual native worker. The host emitted one typed `mcpServer/elicitation/request` with the full Task multi-select schema. The disposable test client selected four exact Task paths (not the “all” alias). The native MCP call and the parent turn both completed; independent inspection returned `complete`. The implementation plan recorded exactly those four selected paths in order, with delivery, Staging, Review and Breakdown roles. No Tasks existed before that form response.

This verifies the actual host form request, response and end-to-end artifacts, not a visual click test in the Desktop renderer. The earlier Desktop single-choice canary was manually clicked. No claim is made that the multi-select renderer was visually inspected.

Evidence parent: `01a2c9a4-975b-7870-ae7f-d9cdd47c1ea7`. The reproducible live diagnostic and saved per-case readback records are separate from ordinary CI.

## DAY-002 follow-up: local 0.15.1-dev.1

The actual Desktop DAY-002 trial saved the user-approved Feature and specification, then stopped during its first decomposition. The native worker proposed three Stories and valid block-sequence YAML in the Feature's `child_refs`. The shared, flat frontmatter parser recognized only flow lists, silently parsed the block as an empty value, and the controller's generic mismatch feedback incorrectly led the worker to search for a prior selected child set.

The smallest owner-correct repair is in ABT's shared artifact parser: recognize flat block sequences and replace entire metadata fields without dangling continuation lines. The native controller reports the actual declared, observed and proposed paths. Replaying the captured proposal revealed three independently invalid raw Stories without the required specification links; the controller now aggregates those native validation failures in one repair request, and the native worker contract explicitly requires the canonical decomposition draft shape or the real raw-format spec link. No validation guard was removed.

Regression coverage: four focused tests for block/flow equivalence, indentless lists, exact field replacement, and a three-child decomposition that corrects all native validation findings before a single synthetic approval. Final local suite: 513 tests discovered, 512 passed, one live Azure skipped. A real signed-in native worker reproduced decomposition against a disposable copy of the accepted DAY-002 Feature and specification. Three exact children were created after one synthetic selection, read back, and the inspector advanced to the next artifact repair before Story breakdown. The live user's original Feature and spec are unchanged. The screenshots also confirm that native choice controls rendered in Desktop; the long Markdown approval prompt remains a separate UX concern, not part of the parser fix.

This is a local qualification candidate, not a published release.

## DAY-002 follow-up: local 0.15.1-dev.2

The Desktop retry passed decomposition and finished the first Story's plan and five Tasks. It stopped at the second Story's artifact repair because the read-only native worker invoked its own ABT `auto-fix-artifact` MCP tool, starting a redundant host-authorization request. The original problem was not a missing user approval.

The child Codex thread now disables its own ABT orchestrator registration (verified on the actual thread's MCP inventory); the worker-mode MCP server also exposes no nested tools and rejects attempted self-calls. The native auto-fix worker uses the controller's supplied findings and returns a typed proposal or clarification, without performing another native critic/permission/persistence sequence. External host permission requests remain unapproved and report the server/tool name when known.

A real signed-in worker resumed a disposable copy of the exact blocked trial. It returned the genuine product clarification through the parent, accepted a **synthetic test-only** answer, and the native coverage reconciliation kept both existing Stories. The subsequent real native worker finished the remaining Story: independent inspection returned `complete` with 14 work items, two plans and eleven Tasks. One Task selection was needed in that final run; all seven existing overdue-Story artifacts (Story, plan, five Tasks) retained identical hashes.

The Desktop screenshots also exposed an oversized approval form. The actual two-Story split changed from 5,678 characters of proposed document text to an 866-character compact review of the exact items/scope/criteria. Full proposed documents remain available through optional paged review; returning to the same review never writes, changes the proposals, or implicitly approves a selection. Native renderer pixel-level improvement requires a fresh Desktop test.

Final local suite: 517 tests discovered, 516 passed, one live Azure skipped; three adapter packaging checks passed. The worker boundary and optional review navigation regressions passed separately. This is a local qualification candidate, not a published release.

## DAY-002: final Desktop qualification for 0.15.1

The user resumed the original live fixture using the same source path after installing 0.15.1-dev.2. The actual Desktop refinement returned `complete`, with two native elicitation interactions during the final resume. Independent readback verified every one of the 14 work items with the native validator: one Feature, two Stories and eleven Tasks. The two plan selections contain five and six Tasks respectively, each ending in Staging, Review and Breakdown. All seven already completed overdue-Story artifacts retained their prior SHA-256 digests. A new native MCP connection invoked the completed source again and returned `complete` with zero decisions, no model execution, and identical hashes for every artifact.

This closes the two observed DAY-002 regressions in the qualified local Codex path. The stable 0.15.1 candidate differs from the verified dev.2 build only in version metadata and the release record. Remote tracker writes and non-Codex controlled workers are not included in live qualification.

## Open decisions are not refinement defects

The successful DAY-002 trial also exposed an ownership defect: a meaningful `@TODO` was treated as an unfinished template by the new inspector. The controller then relayed native worker clarification requests, including product date-format and UX choices. The original native validation allows annotated open decisions. ABT owns conversion of supplied scope into work items, not resolution of product discovery or technical design.

The candidate distinguishes unfilled templates (including a bare `@TODO`) from meaningful open-decision annotations. The same check is used for tickets and plans. Native structural, identity, hierarchy, coverage, selection and approval checks remain unchanged. A worker returning clarification is asked to preserve the missing decision in its proposed artifacts; the controller does not relay the question or synthesize an answer. If it cannot produce a faithful proposal, it reports the specific missing source input rather than inventing scope.

A disposable installed Codex MCP run used a due-date Story idea with explicit open date display and storage decisions. It returned complete with six independently validated work items (one Story, two delivery Tasks, Staging, Review and Breakdown) and one plan. Both open decisions survived in the active Story, plan and relevant Tasks; the native form trace contained exactly two interactions (draft scope approval, Task selection), neither a product/technical question. Re-entry returned complete without decisions or writes. The synthetic test client did not qualify visual layout in Desktop. The live user fixture and stable release were not changed.

## Native MCP Apps review (approved visual design)

The real Codex Desktop 0.179 MCP Apps canary negotiated `io.modelcontextprotocol/ui`, rendered a Feature with two Stories and native review buttons, and received one actual human button decision with the exact proposal revision. The final server receipt matched; the original fixture remained unchanged. This proves the standard host mechanism, not a particular ABT controller path.

The ABT component is a bundled `ui://` resource. The existing refinement controller projects exact proposed Markdown and the relevant artifact hierarchy into a structured review. The component owns no business logic or tracker. When the MCP host advertises the HTML app capability, the native controller suspends on its next review and returns the component payload. An app-only decision call uses the run ID, unique proposal revision, and explicit choice to resume that same controller. The existing form adapter remains the compatibility presentation on capable hosts without MCP Apps. Native approval stages distinguish hierarchy, drafts, refined content and breakdown selection. Parent preparation and child refinement finish before Story breakdown begins; the previous parent-first sequence was superseded by the hierarchy-first correction below. No product or technical clarification interview is introduced.

Pending decisions are in-memory, per connection, never a second durable workflow state. An unanswered review stays pending for the lifetime of its MCP connection, regardless of human review time. Disconnection is an interruption, never an implicit decline; resume from the same source and actual saved artifacts; an exact retry of a decision returns the same result, not a second write. Stale revisions, concurrent changes, invalid selection, declined approval, and unrelated calls cannot advance the pending review. A change request goes back to the owning native skill, not a second authoring implementation. The final result maintains compatibility paths and also presents the actual nested hierarchy.

Qualification: an installed real signed-in Codex worker completed a single Story containing two unresolved product/technical decisions through all four review stages using the standard MCP Apps protocol and a synthetic interactive client. Six work items, one plan, no elicitation interviews, both decisions preserved, re-entry returned complete without questions or writes. A separate Desktop DAY-002 visual run was started against a disposable project. Its first live native tool output identified the exact UI resource and hierarchy review; actual multi-stage user clicks and rendered layout in that trial remain a separate gate. The stable release and original fixture artifacts are not changed by this candidate.

## Hierarchy-first review correction

The initial visual candidate completed a raw Feature but produced the review order Refined → Hierarchy → Drafts → Breakdown. Root cause: the inspector conflated a structurally valid canonical draft with accepted refined maturity; it also enriched the parent before discovering its children. The driver now invokes native generation and native decomposition with the exact in-memory proposed parent bytes before either hierarchy or draft acceptance. The existing native validator resolves proposed parents through an injected lookup, checks identity, format and coverage, and verifies actual persisted links afterward. No provisional ticket files or separate workflow ledger are written. Accepted child and parent drafts record `refinement_maturity: draft`, and the controller runs native enrichment for each and presents a single refined-set review before marking them `refined`. Previously complete unmarked artifacts retain format-based compatibility. Story breakdown follows the accepted non-Task tree, with per-Story task selection and native validation.

A real native signed-in Codex run from a Feature idea returned one Feature and two Stories together on the initial hierarchy review, no writes before approval of hierarchy and drafts, a single refined review of all three items, then two per-Story breakdown reviews. It returned complete with 11 validated items, two plans, preserved open decisions, and zero re-entry decisions or writes. This was an installed MCP Apps protocol trial with synthetic test-only interaction, not a claim of real Desktop user clicks. Exact proposal replay verified prior acceptance criteria were retained in all three refined items.

The live DAY-002 Desktop screenshot confirmed the app rendered, but opening it 35 minutes later displayed a false cancellation. The ABT adapter had treated its 30-minute human-response timeout as a rejected proposal. Human review now has no execution deadline while the connection remains alive; close interrupts without recording a decline. Native worker request timeouts are unchanged.

The subsequent native Desktop screenshot exposed a grid overflow in the app: at the reproduced 810-pixel viewport, the 560-pixel review area contained an implicit 895-pixel grid row, so its content crossed the footer and status. The presentation now uses a bounded scrollable row and stacked panels at narrow widths. Browser regression measures the actual rendered panel, footer and status geometry for both rendered and exact-source previews. The separate approval stages and native controller are unchanged.

The v2 resource then passed a real human-driven Desktop run against the original DAY-002 brief in a disposable develop copy. The user confirmed the resulting experience and supplied the native complete screen. Independent read-only inspection confirmed 12 validated work items (one Feature, two Stories, nine Tasks), two plans, exact parent and plan references, all four source decisions retained, and identical hashes before and after verification. Original fixture config, Git status and artifact hashes were unchanged. The user requested more visible loading feedback; the component now shows an indeterminate, accessible status banner while connecting or applying a decision, hides it on review/terminal/error, and disables repeated submissions. It does not estimate elapsed time or add workflow state.
