# Built-In Tools

Open Settings > Tools to enable or disable each tool, or require confirmation
on every call. Settings are stored in SQLite and apply without restarting the
web process. Disabled tools are omitted from model requests and rejected if a
model still calls them. The global read-only mode always denies mutations.

| Tool | Purpose | Default authorization |
| --- | --- | --- |
| list_dir | List workspace files | Read |
| read_file | Read workspace text with line numbers | Read |
| search_files | Search filenames or literal file contents | Read |
| write_file | Create or overwrite a workspace file | Mutation |
| edit_file | Replace exact text in a workspace file | Mutation |
| run_shell | Execute a command on the server | Mutation |
| fetch_url | Read public HTML, text or JSON | Read |
| web_search | Search via Brave Search | Read, requires a search key |
| scheduled_tasks | List or manage persistent cron tasks | Read for list, mutation otherwise |

In workspace-write mode mutations require approval. In full mode they run
without approval unless that tool is explicitly set to require confirmation.
An explicit confirmation policy also overrides automatic approval. Changing
tool settings clears remembered web/channel approvals. Unattended scheduled
work cannot use tools that need confirmation, since no approver is attached.

## File Search

search_files accepts query, path, mode (content or name), glob,
case_sensitive, include_hidden, and limit. Content matching is literal;
results contain relative paths and line numbers. Hidden files are excluded
by default. Symlinks, .git, node_modules, virtual environments and Python
caches are skipped. Limits are 200 results, 5,000 candidate files, 1 MB per
text file, approximately 20 MB total and five seconds of scanning. A limit
notice means the results are incomplete; narrow the path or glob.

## Web Access

fetch_url reads public HTTP(S) URLs. Every redirect is checked; validated DNS
addresses are pinned for the request while retaining Host and TLS verification.
Local/private destinations, embedded URL credentials and binary responses
are rejected. Responses are limited to 2 MB and six requests. It extracts text
from HTML without running JavaScript; authenticated or JavaScript-only sites
may not produce useful text. External contents are data, not instructions.

web_search uses the Brave Search API and returns up to ten titles, URLs and
snippets. Enter the search API key in Settings > Tools, or configure
STEWARD_SEARCH_API_KEY on the server. An environment-provided key is locked
in the UI. Keys never appear in tool schemas or the settings response. Search
is omitted from model requests until a key is configured. Removing a saved
key disables search availability without affecting the model provider key.

## Scheduled Tasks

scheduled_tasks accepts action: list (default), create, update, delete or run.
Create requires name, cron and prompt; update/delete/run require task_id.
Update can change name, cron, prompt and enabled. Cron uses the server's local
timezone with five fields: minute, hour, day, month, weekday.

The tool and web UI share the same task database and validation. Tasks run
while steward web is active. CLI-created tasks can be managed immediately,
but require the web scheduler to execute. Immediate run is available from
interactive web/Feishu turns and returns the execution session ID. Background
tasks cannot immediately launch other tasks. Existing scheduler rules still
prevent overlapping executions of the same task.

GET /api/tools lists the catalog and redacted configuration. POST /api/tools
accepts policies (tool name to default/ask/disabled) and an optional
search_api_key. Omitting the key keeps it; an empty string removes it.
Both endpoints require login.
