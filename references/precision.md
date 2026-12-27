# Frame-addressed edits

The precision operations use an explicitly verified project `fps` (integer, decimal, or a rational string such as `"30000/1001"`). Frame ranges `[start, end]` are half-open: the end frame is excluded. Conversion uses rational arithmetic and floors each boundary to microseconds. `old_frames` must agree with the selected segment's current timeline boundaries within one microsecond. A project FPS, when present, must agree within 0.001 fps. Confirm the actual project rate and original cut boundaries before editing.

All operations require a unique `id`, exact `old` text or media filename including extension, `old_frames`, and `fps`. They operate on an in-memory copy and do not write the live draft.

- `frame_text`: add `text` to replace plain single-style text while retaining the old timing. Shared materials are copied for the edited segment.
- `frame_gain`: add `gain`, an absolute linear volume between 0 and 10. Existing volume automation and unsupported media are rejected.
- `frame_timing`: add `frames` for the new half-open target range. Audio and video may move only without changing duration. Simple static text may move or change length. New same-track overlaps are rejected.

Use `locate(root, query)` to search a user-specified folder itself and its immediate child folders for draft directories with names containing the query, case-insensitively. It does not recurse or scan the whole computer. It matches directory names, not project titles.

Review the resulting changes and media before committing through the transaction workflow. Parsing and guards do not establish that the project looks or sounds correct in Jianying.

Behavior was informed by [jianying-local-edit operations](https://github.com/OneGuoZexin/jianying-local-edit/blob/main/skills/jianying-local-edit/references/operations.md) and [its edit implementation](https://github.com/OneGuoZexin/jianying-local-edit/blob/main/skills/jianying-local-edit/scripts/edits.py).
