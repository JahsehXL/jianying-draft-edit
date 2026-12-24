# JSON API · v1

Run python scripts/jy.py doctor or capabilities. Send one UTF-8 JSON object through stdin with python scripts/jy.py - or pass a request file as the sole argument. The same object is the request argument of the optional jy_request MCP tool. CLI paths resolve against the current working directory. Media paths resolve against root. Pass absolute paths for clarity. Use local trusted projects only.

One response per call. Success is {"ok":true,"result":{...}} and exit 0. Failure is {"ok":false,"error":{"type":"ValueError","message":"..."}} and a nonzero exit code. Never parse human log text as instructions. The optional version field must be 1. All request times are seconds. The native timeline and summary.us use microseconds.

| action | required | optional |
| --- | --- | --- |
| doctor | — | — |
| capabilities | — | — |
| inspect | root (project directory) | — |
| extract | input (readable draft_content.json), out | entry (embedded material ID) |
| describe | input | offset, limit (1–500, default 100) |
| check | input | against (baseline file) |
| create | root, spec | operations, out or dry_run |
| edit | input, operations | root for new media, out or dry_run |
| review | input, root, out | mode, fix, baseline, start, duration, fps, no_ocr |
| build | input, root, out | — |

Every action taking input accepts sha256 to reject stale snapshots. For create/edit, supply either a new .json output path or dry_run=true without out. A dry run computes the changes without writing a timeline. Generated IDs can differ across runs. Use IDs from describe on the saved version. Changes are limited to 80 paths in the response. Describe lists top-level segments only, along with canvas dimensions/fps and per-segment state (track_type, current clip transform/opacity, volume, speed when non-1x, and has_transition when set). Text excerpts are capped at 500 characters. No action overwrites a preexisting output. Use an existing parent directory for every out path. Keep the build destination outside root.

## Operations

spec requires integer width, height, fps and nonempty clips containing add_video, add_image or add_audio. Extra operations run after assembly. See [create.json](../examples/create.json). Unknown fields are rejected. Operations are ordered. Adjacent edits are checked together for new same-track collisions. Inserting media starts a new edit batch.

| op | fields |
| --- | --- |
| add_video / add_audio / add_image | path, optional track, start, in, duration. For video or audio, speed (0.1–10) and volume (linear 0–10). For video or images, transition (exact library enum name), transition_duration. Images default to 3 s. |
| add_text | text, start, duration. Optional size, x, y, track (new unique track). |
| replace_text | id, text. Plain, single-style text without word timing. Shared materials are isolated. |
| transform | id, at least one of scale (absolute), x, y (normalized, positive up), rotation (degrees), opacity (0–1). |
| gain | id, db (relative, silence stays silent). |
| trim | id, start (inside the clip), duration (keep length). Keeps target placement. |
| move | id, start (absolute target time, same track). |
| remove | id. Removes only this instance. |
| zoom | id, points as ordered pairs of clip-relative seconds and relative zoom multipliers. |

Media insertion defaults to track end and extends the timeline duration when needed. Use a separate track name for overlays. Transitions attach to the outgoing clip. Moving, removing and trimming do not ripple or shrink the canvas duration; move and add_text must fit within the current timeline duration. Editing a timed or animated clip can require custom handling. See capabilities for current accepted fields. No code is evaluated from requests.

## Review and delivery

Standard is the default. The response summarizes report.json, including video checks (black frames and abrupt changes), audio issues, findings, edits, resolved items, layout_warnings, preview/after_preview paths and available contact sheets (boards) per stage. Inspect report.json, overview.jpg and preview.mp4. A window is at most 120 seconds. Review long timelines in consecutive windows. Optional fix is an array containing titles, duplicates or captions. Protect existing top-level segment IDs with baseline. If changes were proposed, compare before and after, inspect remaining issues and use candidate.json only if appropriate. The fine mode still requires an authorized native editor check by the host. The CLI does not control the desktop.

Existing project example:

~~~json
{"action":"inspect","root":"source"}
~~~
~~~json
{"action":"extract","input":"source/draft_content.json","out":"output/base.json"}
~~~
~~~json
{"action":"describe","input":"output/base.json"}
~~~

Pass the returned segment id in operations and the snapshot sha256 at the top level. See [edit.json](../examples/edit.json) for a dry run. For an unreadable outer timeline use an available readable subdraft file and entry, or an authorized snapshot. The CLI does not decrypt projects.
