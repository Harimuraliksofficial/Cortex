# Cortex PBL walkthrough and release audit

## The pitch

> I switched coding tools halfway through a feature. The new session still knew why we changed the plan, what had already failed, and what to do next.

1. **Start with the problem.** The campus festival has one ticket left. Two simultaneous requests both got it. Ask what context the next coding session needs to continue.
2. **Run the live handoff at 720 bytes.** While it runs, explain that Client A checkpoints the work and closes. Client B opens a new MCP connection and starts from the same checkout.
3. **Open the two receipts that matter.** Compare recall before the checkpoint with the new client's response. Point out the current decision, the failed approach, and the exact next test. Show the graph edge that retired the old decision. Open actual recall on `main` if a judge asks about Git.
4. **Invite a judge to choose the smaller cap.** Re-run at 256 bytes and ask which parts the new agent can still use. The response shows the tradeoff and the checks report exactly what survived.
5. **Close with the evaluation.** “We measured whether the right project fact arrived and whether the response obeyed its cap.” The 30-case benchmark uses labeled synthetic queries. Future evaluation should measure whether independent coding agents finish the next task correctly.

Use the scripted live demo as the primary walkthrough. For a client-to-client showcase, rehearse the same workspace and database in two installed coding clients ahead of time, and keep the terminal check available during judging.

## What was right and what needed work

| Area | Original behavior | Current behavior and implications |
| --- | --- | --- |
| Capture | Four small MCP tools and explicit decisions, failed attempts and handovers. | Preserves useful intent and next actions. Capture is opt-in through tool calls. Raw chats, code diffs and explanation of arbitrary code changes require another ingestion layer. |
| Git | Handovers already used a branch filter. Recall of decisions and supersession were repository-wide. Detached HEAD defaulted to main, and quoted paths could be misread. | Recall and replacements use repository plus branch. Detached HEAD gets a distinct scope. Git status parses NUL-delimited paths. A checkout change does not convert saved memory into a new branch's memory. |
| Context | Word count underestimated dense text. Other sections bypassed the budget, and one oversized memory stopped the remaining scan. The reported savings used a modeled baseline with fabricated constants. | All returned bytes are counted and smaller items can still fit. Demo reports bytes against its real fixture and measures facts recovered. Precise model tokens and protocol overhead belong at the client boundary. |
| Current decisions | The graph modeled replacement, but proposed writes could retire active records and multi-step writes could partially commit. | Only accepted memories supersede active records of the same subject, kind and branch. Replacement and checkpoint writes are transactional. |
| Trust and removal | Source labels were caller-controlled. The deletion endpoint omitted repo_path and advertised a zero-leak guarantee based on a partial scan. | Labels remain advisory. The tool now honors repo_path and deletes matches in graph record fields. Physical storage, backups, client logs and previously exported context have separate retention. |
| Evidence | Scripts printed success without exercising real client switching or reliably checking branch isolation. | Regression tests cover boundaries. A live MCP run opens two processes with an isolated store. A labeled query evaluation measures retrieval and budget compliance. |

## Release priorities

1. **Before judging:** Confirm setup in two actual coding clients. Run the demo twice, rehearse the smaller cap, and record a short backup demo on the presentation machine. Say “scripted MCP clients” when presenting the bundled fixture.
2. **Before a broader local pilot:** Add CI across operating systems and stress-test simultaneous clients, database open and recovery, conflicting writes and upgrade rollback. Verify export and restore on a copy of the store. Kùzu's archived upstream makes a maintained storage path a release gate. [Kùzu releases](https://github.com/kuzudb/kuzu/releases)
3. **For the FAIML evaluation:** Collect representative handoffs with permission. Label the facts a new agent actually needs. Compare no memory, full transcript, latest checkpoint, and ranked recall. Measure required facts recovered, stale facts included, task success with a fresh agent, latency, and tokens under each client's tokenizer. Include paraphrases, multilingual text and distractors. Only add semantic retrieval if those results expose a gap.
4. **Before team or hosted use:** Add authenticated workspace ownership, explicit approval state for provenance, scoped capture and retention, provenance linking, and a migration plan for local paths and branch history. Decide how retries, multiple worktrees and device switching should identify the same project.
