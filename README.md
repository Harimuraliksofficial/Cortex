# Cortex | Project memory for coding agents

Cortex is a local Model Context Protocol (MCP) server. One coding client records project decisions and a task checkpoint. Another client can reopen the same workspace and recover the information it needs to continue. FastMCP serves the tools over stdio. Kùzu stores the records and the relationships between decisions on disk.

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
| `forget` | Logically delete matching records in one checkout. Use `all_workspaces=true` only for an explicitly authorized database-wide deletion. |

Use the recorded project guidelines in [AGENTS.md](AGENTS.md) to prompt clients to save and recall at the right times. Save a checkpoint before switching tools or before the conversation limit approaches. Capture depends on the client making the tool calls. Move code changes through Git or share the same working tree. A checkpoint captures paths and supplied descriptions.

### Context sizing

The context window is the amount of input and output a model can handle in a request. Cortex controls how much recall text it contributes to the input window. The `token_budget` argument retains its MCP name for compatibility. Cortex measures UTF-8 bytes and caps the entire recall string, including headings, handover and Git paths. The cap excludes MCP and client formatting. A client's tokenizer can calculate the precise model cost.

Recall prioritizes next steps and blockers, ranks matching memories by word overlap in titles, topics, keys and content, then adds summary and file details that fit. Large entries are skipped as complete units. Failed attempts are surfaced when relevant, and proposed text stays out of recall. A score describes lexical overlap. Same-branch records are selected without branch inheritance or automatic merge. Repositories are scoped by local checkout path.

### Storage and trust

Cortex is a local tool for trusted clients running under one user account. Project and branch scopes organize retrieval. The calling client can choose the workspace and supply provenance labels. Those labels support review rules. Deployment across users requires a verified identity and authorization model.

The database is opened per tool call. Existing recall stores are opened read-only. The first call can initialize a new store. Concurrent access is subject to Kùzu's database file locks, and busy operations can be retried. Keep backups of important stores and treat `forget` as logical deletion. Kùzu upstream is archived, and this build pins the version used by the test suite. [Kùzu releases](https://github.com/kuzudb/kuzu/releases)
