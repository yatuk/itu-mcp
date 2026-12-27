# İTÜ MCP

Ask your assistant about your own Istanbul Technical University (İTÜ) courses and records: what changed since you last looked, what is due this week, your grades and what your GPA would be with different results, how many hours you can still miss, your schedule and exams, which sections still have seats, what is left to graduate, and the history of any course. Unofficial and open source; not affiliated with İTÜ.

One folder, two plugins: Claude Code reads `.claude-plugin/` and `.mcp.json`, Antigravity reads `.antigravity-plugin/` and `mcp_config.json`. The skill is shared.

## What it contains

- A local MCP server (`itu-mcp`, started with `uvx`) with more than 110 tools (90 on by default) for Ninova, OBS, the student Portal, İTÜ mail, the public course schedule, the course archive and campus services.
- A skill that tells the assistant which tool answers which kind of question. It is loaded only when a question is about İTÜ.

The server is a local program. Chat on claude.ai does not start local servers.

## Set it up

1. Install [uv](https://docs.astral.sh/uv/) so that `uvx` is on your PATH.
2. Store your İTÜ account in the operating system's keychain. Run this yourself in a terminal; never give the password to the assistant:

   ```bash
   uvx --from "itu-mcp[keyring]" itu-mcp setup
   ```

3. Add the plugin.

   Claude Code:

   ```bash
   claude plugin marketplace add yatuk/itu-mcp
   claude plugin install itu-mcp@itu-mcp
   ```

   Antigravity:

   ```bash
   git clone https://github.com/yatuk/itu-mcp.git
   agy plugin install itu-mcp/plugin/itu-mcp
   ```

If `itu-mcp connect` already added the server to the same assistant, keep only one of the two. With both, every tool is there twice: `claude mcp remove itu` or `agy mcp remove itu` removes the other one.

Tools that read only public pages (course schedule, archive, academic calendar) work without an account.

## Use it

Ask in Turkish or English, for example:

- "İTÜ'de son baktığımdan beri ne değişti?"
- "Hangi derste kaç saat devamsızlık hakkım kaldı?"
- "Bu dönem hepsinden BB alırsam genel ortalamam kaç olur?"
- "Which courses do I still need to graduate, and when are they offered?"

Tools that change something (sending mail, uploading an assignment, registration drafts, contact details, Kovan files) show a preview first and ask you to confirm. Real course registration is off. The [security notes](https://github.com/yatuk/itu-mcp/blob/main/docs/security.md) list the settings that switch each of them off.

## Data

The server runs on your computer. It sends your İTÜ password only to İTÜ's own sign-in, Moodle and mail servers, and to Kovan if you turn that group on. It also reads public sources without any account data, such as the course archive at itu-ders.com. Session cookies, tracking state and downloaded files are stored locally under `~/.ninova_state`. Nothing is sent to the plugin's author and there is no telemetry. What the tools return is passed to your assistant as part of the conversation.

Source, documentation and issues: https://github.com/yatuk/itu-mcp
