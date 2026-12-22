# Install Cortex on Windows

**Windows 10 or 11, 64-bit x64 • Cortex 1.2.2 • Antigravity, Claude Desktop and Codex**

Install once per Windows account. Follow sections 1–3, then check the apps you use. You can skip the manual configuration unless an app is missing Cortex. No ZIP, clone, API token or separate server window is required.

## 1. Open the right terminal

Install the desktop apps you plan to use. Open each once, sign in and quit. For Claude, also click the **^** near the Windows clock, right-click Claude and choose **Quit**.

Press **Windows**, type **PowerShell** and open **Windows PowerShell** as your normal user. Any folder works. Use this separate window because the apps should be closed. Paste commands with Ctrl+V and press Enter. Keep this window open until setup finishes. Only the test prompts in section 5 go into AI chats.

## 2. Check the prerequisites

Run these lines in PowerShell.

~~~powershell
py -3.11 -c "import sys,struct; print(sys.version.split()[0], struct.calcsize('P')*8)"
git --version
curl.exe --version
~~~

Look for **3.11.x 64**, a Git version and a curl version. If Python or Git is missing, run just the corresponding command below. Accept the installer prompts, then close and reopen PowerShell and repeat the checks.

~~~powershell
winget install --id Python.Python.3.11 -e
winget install --id Git.Git -e
~~~

If winget is unavailable, install [Python 3.11 for Windows](https://www.python.org/downloads/release/python-3119/) with the launcher and [Git for Windows](https://git-scm.com/download/win). If curl is missing, use Windows Update or ask your device administrator. Stop if a check still fails.

## 3. Install and connect automatically

Paste this entire block into PowerShell. It downloads the [versioned installer](https://github.com/Harimuraliksofficial/Cortex/blob/7c4c6809b81344b77134c9e1189451780b3b447b/installer/setup_cortex.py), checks its SHA-256 fingerprint and runs it only if the file matches.

~~~powershell
& {
    $file = Join-Path $env:TEMP "cortex-setup-122.py"
    curl.exe -fL --retry 2 "https://raw.githubusercontent.com/Harimuraliksofficial/Cortex/7c4c6809b81344b77134c9e1189451780b3b447b/installer/setup_cortex.py" -o $file
    if ($LASTEXITCODE -ne 0) { throw "Download failed. Check your connection." }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne "3B016F15555AC1B11615C312482B483FD75AD41A5C7CE8431541E85356D06CED") { throw "Installer mismatch. Stop here." }
    py -3.11 -I $file
    if ($LASTEXITCODE -ne 0) { throw "Setup did not finish. Check the error above." }
}
~~~

The script installs [cortex-meow](https://pypi.org/project/cortex-meow/1.2.2/) in a separate Python environment, downloads the local semantic model, tests MCP and adds settings for all three apps. It backs up changed settings beside the originals. Existing Cortex or knowledge-brain connections are left alone.

- **MCP recall passed** means the server started. Wait for the remaining steps.
- **Added Cortex** or **Already configured** means the entry is in that settings file.
- **SKIPPED** means an older connection exists. Check it in section 4 before adding anything.
- **Restart all three apps. Test with this project** is the finish line. Copy the full folder path after that message. It ends in Cortex-Test.
- A model download warning means keyword retrieval can still work. Retry section 3 when the network permits access to Hugging Face.

## 4. Check each app

### Google Antigravity

1. Reopen Antigravity. Open the **Cortex-Test** folder printed by setup.
2. Click **Plugins → Installed** and scroll to **MCP Servers**. Earlier versions may call this **Customizations**. If the section is hidden, use **Settings → General → Interface Layout → Software Engineering**.
3. Find **cortex**. Enable it if disabled. For an existing entry, use **⋮ → Restart**. Check that tools such as **recall** and **remember** are available.
4. If missing, use **Copy Config File Path** in the MCP Servers header and open that path in Notepad. Older IDE versions may show **Agent panel → ⋯ → MCP Servers → Manage MCP Servers → View raw config**. Use the JSON fallback below, save and refresh or reopen Antigravity.

[Google MCP instructions](https://antigravity.google/docs/mcp/)

### Claude Desktop

1. Open the Windows desktop app. Click your profile → **Settings → Desktop app → Manage** beside **Extensions**.
2. Find **Local MCP servers**. In older versions use **Settings → Developer → This computer**. Check the status of **cortex**.
3. Open a new chat. Click **+ → Connectors** and enable Cortex if necessary. Approve the expected tool call when prompted.
4. If missing, choose **Edit Config** in the local server settings if offered. Open **claude_desktop_config.json** in Notepad. Use the JSON fallback below. Save, quit Claude from the system tray and reopen it. Use the desktop app's own config location for Microsoft Store installs.

[Claude Desktop instructions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

### OpenAI Codex

1. Open Codex and select the same **Cortex-Test** folder.
2. Open **Settings → MCP servers**. Look for **cortex** and enable it.
3. If missing, select **Add server** or **Add custom server**, choose **STDIO**, enter **cortex** as the name and **serve** as the single argument. For Command, paste the full path printed by the PowerShell command below. Leave environment variables and working directory empty. Save and restart Codex.

~~~powershell
(Get-Item "$env:USERPROFILE\.cortex\friend-1.2.2\Scripts\cortex-cli.exe").FullName
~~~

If using Codex CLI, run `codex mcp get cortex` in PowerShell to inspect the same user configuration. [Codex MCP instructions](https://developers.openai.com/codex/mcp/)

## 5. Test real memory transfer

Use the same Windows account and project folder in every app. Use a fresh conversation each time. Only paste the text in each quote into its corresponding chat. If asked, allow the specific Cortex tool call.

**Antigravity — save**

> Use Cortex remember in the open project. Save a user decision titled Demo mascot, subject key demo.mascot, value Amber Otter 614. Save it only in Cortex. Show the save confirmation.

**Claude Desktop — read**  
Replace PATH_HERE with the full folder path printed by setup, for example C:\Users\Sam\Cortex-Test.

> Call Cortex recall with repo_path "PATH_HERE" and query "demo mascot". Report the project name and the saved value. If missing, say so. Do not read project files.

Expect **Cortex-Test** and **Amber Otter 614**. Then send this in Claude, replacing PATH_HERE again.

> Use Cortex remember with repo_path "PATH_HERE", authority user, title Demo mascot, subject_key demo.mascot and replaces_previous true. Save the new value Blue Finch 82.

**Codex — check the update**

> Call Cortex recall for the open project. What is the current demo mascot? Show only the current value.

Expect **Blue Finch 82**. Check the tool activity in each app. Registration makes Cortex available. It does not guarantee every model will call it on every prompt.

## Manual JSON fallback for Antigravity or Claude Desktop

**Only if Cortex is missing.** Run this block in Windows PowerShell. It copies JSON for this laptop to the clipboard. The command belongs in PowerShell. The resulting JSON belongs in the app's configuration file.

~~~powershell
& {
    $exe = Get-Item "$env:USERPROFILE\.cortex\friend-1.2.2\Scripts\cortex-cli.exe" -ErrorAction Stop
    $config = @{ mcpServers = @{ cortex = @{ command = $exe.FullName; args = @("serve") } } }
    $json = $config | ConvertTo-Json -Depth 5
    $json | Set-Clipboard
    $json
}
~~~

1. Back up the app's config file. For Antigravity the standard path is `%USERPROFILE%\.gemini\config\mcp_config.json`. For classic Claude Desktop it is `%APPDATA%\Claude\claude_desktop_config.json`. Prefer the path opened by the app.
2. If the file is empty or contains only `{}`, paste the entire clipboard with Ctrl+V.
3. If it already contains settings, paste into a separate blank Notepad tab first. If **mcpServers** exists, copy only the **"cortex"** entry and its matching object into **mcpServers**. Otherwise copy **"mcpServers"** and its matching object inside the existing outer braces. Separate neighboring entries with one comma. Keep existing entries. Avoid duplicate Cortex connections.
4. Press Ctrl+S, fully quit and reopen the app and repeat section 4. Never paste a local executable path into a remote URL field.

## If the test fails

After saving the first fact, run this direct check in PowerShell.

~~~powershell
& {
    Set-Location "$env:USERPROFILE\Cortex-Test" -ErrorAction Stop
    & "$env:USERPROFILE\.cortex\friend-1.2.2\Scripts\cortex-cli.exe" recall "demo mascot"
}
~~~

- **Direct check works but chat fails** — check the app's connection, tool permissions and exact project folder. On managed devices, ask your administrator whether local MCP servers are allowed.
- **No saved value** — confirm the first app actually ran remember successfully. Use the same project root and Git branch.
- **Settings error** — read the file path in the error. Restore a valid backup before retrying. Setup saves existing files with a .before-cortex- suffix. Do not delete unrelated server entries.
- **Disconnect** — disable Cortex in the app or remove only its server entry. Keep the .cortex folder if you want to retain memories.

Use sample data. Graphs are local, but retrieved text can be sent to the selected AI provider.


