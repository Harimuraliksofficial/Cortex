# Cortex | Project memory for coding agents

Cortex is a local Model Context Protocol (MCP) server. One coding client records project decisions and a task checkpoint. Another client can reopen the same workspace and recover the information it needs to continue. FastMCP serves the tools over stdio. Kùzu stores the records and the relationships between decisions on disk.

Install or upgrade with `python -m pip install --upgrade "cortex-graph-memory[semantic]"`. Restart connected clients after upgrading. Run `python -m brain.install_vectors` for local semantic matching.

Version 1.2.2 includes per-project graphs, terminal access and improved current background color recall across clients.

## Memory retention

Save short-lived context with `remember(kind="temporary", ttl_hours=24, ...)`. Cortex accepts a lifetime of 1–720 hours and returns the UTC expiry. Recall excludes expired notes immediately. The next successful `remember` or `handoff` in that project removes expired rows across its branches. `purge_expired` previews the count by default. Pass `dry_run=false` to run cleanup immediately.

Decisions, constraints, preferences, failed attempts and handoffs have no automatic expiry. Replacing a decision retires it from normal recall and keeps it available for history requests.

Use `forget(target="<record ID>", exact_id=true, dry_run=true, repo_path=...)` to preview removal of a specific note or handoff. Omit `dry_run` or set it to false to delete an authorized match. The existing text match can delete multiple records, including historical ones, within the project. Exact-ID deletion covers only the requested record. Use a text preview if you want to find related copies in saved notes and handoffs.

In a client with the Cortex prompt hook enabled, send `Forget the Cortex memory "Old release plan"` as a standalone message. The hook calls the MCP `forget` tool before recall. An exact title must identify one memory on the current branch. If several match, Cortex returns IDs and waits for you to choose. Send `Forget the Cortex record <UUID>` to remove a particular memory or handoff within the open project. In clients without the hook, tell the agent to use the Cortex `forget` tool with `exact_title=true` or `exact_id=true`. Review a dry run for broad text matches.

`forget` removes matching records and graph edges from the local database. Its scope does not include earlier chat messages, committed shared notes, Git history, copies in other databases or backups. It provides logical database deletion and does not guarantee forensic erasure from disk.

## Run the judge demo

Use Python 3.10 or newer and Git. From the repository root, run:

```powershell
python -m pip install -e ".[dev]"
python -m scripts.demo
```

Open [the local demo](http://127.0.0.1:8765/) and click **Run the live handoff**. The demo uses a scripted ticketing conversation, real MCP calls to two independent server processes, and a fresh temporary Git repo and database per run. It works without an LLM account or API key after dependencies are installed. See [the PBL walkthrough and release audit](PBL.md) for the pitch, evidence and remaining work.

```powershell
python -m scripts.demo --check
python -m scripts.benchmark_30_sessions
python -m pytest -q
```

The benchmark scores 30 labeled synthetic queries. It reports required matches, other memories included, response size and measured service time.

## Connect a coding client

Install Cortex from the checkout and configure the client's stdio MCP server to launch `cortex-brain` or `python -m brain.server` using the installation's absolute executable path. Set the same absolute `CORTEX_DB_PATH` in all clients. The default is `~/.cortex/cortex.kuzu`. An existing `~/.knowledge-brain/brain.kuzu` is reused if the new default does not exist. Pass the same absolute checkout path as `repo_path` in tools, or configure `CORTEX_REPO_PATH` for a single-workspace client. When both are omitted, tools use the server's launch directory. The checked-in JSON configs are starting points for clients that support those formats.

### Recall across project graphs

Cortex creates a graph such as `cortex.projects/Project-A--<id>.kuzu` for each checkout root. The suffix keeps same-named projects distinct. All branches of a checkout share its graph and remain scoped at query time. `CORTEX_DB_PATH` now identifies the legacy source and the location of the adjacent project directory. On the first access to a project, Cortex copies its memories, handoffs, expiration dates and supersession edges from the legacy database. The legacy file remains a backup, and forget affects the active graph only. Upgrade or restart every client that writes memory before continuing so an old server cannot keep writing to the legacy file.

- Ask the agent to **List my Cortex projects**, or run `python -m scripts.brain_cli list-projects`. A project appears after Cortex accesses its folder. Open an older project and run recall once to register it.
- In project C, ask **Use @project:Project-A and @project:Project-B to compare their deployment decisions.** Use the full tags from the list if folder names collide. The list also shows a folder of small Markdown references. If your client can attach local Markdown files, attach those references and ask it to use Cortex recall for their project tags.
- Untagged questions stay in the open project, even when other project names appear in the question. In a client that forwards attachments, use **+** to select Markdown references in ~/.cortex/cortex.projects/Attach. Keep the binary graphs local. If the hook cannot see attachments, paste the tags directly. Verify the source labels in the result.
- Attached references take priority over prompt tags. Selected lookups use only those graphs on their checked-out branches, excluding live workspace changes and shared Git notes. Invalid references fail without a fallback. Up to five graphs share one byte budget, most recently modified graph first. Focused questions prefer the latest value of a repeated fact. Ask for history to inspect older values.
- Project selection only affects recall. Changes and deletions still use the explicitly selected workspace. A locked workspace exposes only its own graph.

From the installed Python environment, generate a config with absolute paths:

```powershell
python -m scripts.mcp_setup codex --workspace C:/projects/campus-tickets --db C:/data/brain.kuzu
python -m scripts.mcp_setup claude --workspace C:/projects/campus-tickets --db C:/data/brain.kuzu
python -m scripts.mcp_setup antigravity --workspace C:/projects/campus-tickets --db C:/data/brain.kuzu
python -m scripts.mcp_setup check --workspace C:/projects/campus-tickets --db C:/data/brain.kuzu
```

Merge the generated server entry into Codex's config.toml, Claude Code's project .mcp.json, or Antigravity's MCP configuration. For OpenCode, use `opencode-v1` or `opencode-v2` according to your installed version. The `check` command launches Cortex using the same interpreter and paths, verifies the four tool names over stdio, and runs recall. The check can initialize a new database if the file does not exist.

| MCP tool | Behavior |
| --- | --- |
| `remember` | Record a decision, constraint, preference or failed attempt. Use a stable `subject_key` and `replaces_previous=true` for a replacement on the current branch. |
| `handoff` | Save the summary, next steps, blockers and Git dirty paths. Atomically close the previous checkpoint on that branch. |
| `recall` | Retrieve the same branch's checkpoint and relevant active memories. The response fits the supplied cap. |
| `forget` | Logically delete matching records in one checkout's active graph. |
| `list_projects` | List project tags and the folder of Markdown reference files. |

Use the recorded project guidelines in [AGENTS.md](AGENTS.md) to prompt clients to save and recall at the right times. Save a checkpoint before switching tools or before the conversation limit approaches. Capture depends on the client making the tool calls. Move code changes through Git or share the same working tree. A checkpoint captures paths and supplied descriptions.

### Context sizing

The context window is the amount of input and output a model can handle in a request. Cortex controls how much recall text it contributes to the input window. The `token_budget` argument retains its MCP name for compatibility. Cortex measures UTF-8 bytes and caps the entire recall string, including headings, handover and Git paths. The cap excludes MCP and client formatting. A client's tokenizer can calculate the precise model cost.

Recall prioritizes next steps and blockers, ranks matching memories by word overlap in titles, topics, keys and content, then adds summary and file details that fit. Large entries are skipped as complete units. Failed attempts are surfaced when relevant, and proposed text stays out of recall. A score describes lexical overlap. Same-branch records are selected without branch inheritance or automatic merge. Repositories are scoped by local checkout path.

### Storage and trust

Cortex is a local tool for trusted clients running under one user account. Project and branch scopes organize retrieval. The calling client can choose the workspace and supply provenance labels. Those labels support review rules. Deployment across users requires a verified identity and authorization model.

The database is opened per tool call. Existing recall stores are opened read-only. The first call can initialize a new store. Concurrent access is subject to Kùzu's database file locks, and busy operations can be retried. Keep backups of important stores and treat `forget` as logical deletion. Kùzu upstream is archived, and this build pins the version used by the test suite. [Kùzu releases](https://github.com/kuzudb/kuzu/releases)

## Terminal access

Install the wheel in your Python environment or run "python -m pip install ." from the checkout. Keep that environment available to the AI clients.

For a new user, run only the commands for clients you use. Check existing registrations first with "codex mcp list", "claude mcp list" or "opencode mcp list". Skip clients that already have Cortex or knowledge-brain. Append --preview to see the registration command before running it.

    cortex-cli connect codex
    cortex-cli connect claude
    cortex-cli connect opencode

Restart the CLI in your project directory. Ask it to call Cortex recall with the absolute project root. Registration makes tools available. Automatic invocation depends on client instructions and hooks.

To call the MCP server directly without a model, run these from your project directory.

    cortex-cli projects
    cortex-cli recall "website color"
    cortex-cli recall "compare decisions" --project Alpha --project Bravo

Use the full @project: tags shown by projects for duplicate folder names. Selected projects replace the current project for that recall. The default store is shared with local Cortex clients. Set CORTEX_DB_PATH before running the CLI if using a custom store.
