# Jianying Draft Edit

[简体中文](../README.md) · [Download](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) · [JSON reference](api.md)

Local editing tools for Jianying desktop projects. Your AI agent interprets the brief, inspects sources and proposes edits. This project creates editable timelines, renders approximate previews, reports problems and builds independent draft folders. It is an independent project and does not require a particular model provider.

## Choose an integration

- **Agent Skills** — load [SKILL.md](../SKILL.md) from the extracted folder.
- **Local execution** — invoke scripts/jy.py with a request file or JSON on stdin. Run doctor and capabilities first.
- **MCP stdio** — install requirements-mcp.txt and launch scripts/agent_server.py with --workspace pointing to a dedicated trusted project. Place source media or projects in a subfolder such as media/ or source/ so build can write outside root. See the [configuration example](agents.md#本地-mcp). Call jy_capabilities, jy_request and optionally jy_preview (check review's boards field for available sheets). Writes are limited to output/<new-name> inside that workspace. MCP does not build nested wrappers. Use the local CLI for those after reviewing the referenced files.
- **Chat-only models** can draft requests but cannot operate local files on their own.

## Quick start

Use Python 3.10+ and put FFmpeg and FFprobe on PATH. Example for PowerShell, from the extracted project directory:

~~~powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py scripts/jy.py doctor
& $py scripts/jy.py capabilities
~~~

Place a permitted video of at least three seconds at media/source.mp4. Create an output folder. Run the create, describe and review examples in [examples](../examples), passing their filenames to scripts/jy.py. Inspect output/review/before/preview.mp4 and report.json. Use build.json to create a separate local draft, or set its output to a new directory in your actual draft library before building.

For existing work, inspect a copy, extract a readable timeline, identify top-level segment IDs and dry-run edits before saving a candidate. Run standard review, compare before and after, preserve the original. Split long reviews into windows of up to 120 seconds. Keep source media in place.

## What to expect

The JSON API covers media placement, trims, transforms, level changes, titles, text replacement, non-ripple moves and removals, and simple zooms. Additional Python tools support isolated dialogue analysis, manually seeded feature tracking and transparent overlays. The host agent can write project-specific Python for other supported library features.

No decryption, live synchronization, automatic speaker recognition or complete reproduction of native effects. Review output is an approximation. Verify sensitive edits in Jianying. Tested locally on Windows with Python 3.12. Older samples were checked in Jianying Pro 12.0.0.15020. No compatibility guarantee for other versions or agent clients.

Use trusted media only. Requests can expose filenames, text and preview frames to the host and its AI provider. Do not share private project data. The server uses the local user's permissions and is not an OS sandbox.

## License

Copyright © 2026 JahsehXL. [AGPL-3.0-only](../LICENSE) for original code and documentation starting with v0.3.0. The earlier v0.2.0 release retains its historical MIT license. Third-party components and media have their own terms.
