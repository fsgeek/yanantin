# Landing question: Graph mail and calendar runs

**Status:** open, 2026-12-26, for yanantin's steward. Register item `graph-mail-calendar`.

## What exists
- Collectors: `src/yanantin/collector/msgraph/{mail,calendar}.py`, run by
  `scripts/collect_msgraph.py mail|calendar` (shared Graph sign-in: `msgraph/auth.py`, also used by
  `scripts/collect_onedrive.py`). Raw runs under `~/.yanantin/collect/msgraph-{mail,calendar}/<UTC time>/`,
  0700/0600, with MANIFEST.json and delta.json. Every item is kept as Graph returned it.
- Ids are Graph **immutable ids** (`Prefer: IdType="ImmutableId"`): a message keeps its id when it is
  moved between folders. A move still appears in delta as `@removed` in one folder and a new item in another.
- Nothing is landed. No scheduling unit is installed.

## The question
Where do messages and events land, and in what shape? The existing models give two candidates, and the
choice is not mechanical:

1. **Activity facts** (`FactRecord` in the `ActivityStreamStore`, as `land_onedrive.py` writes walk facts).
   One fact per item state, `id = uuid5(source, f"{item id}:{changeKey}")` so relanding is idempotent and
   each change is a new append-only fact. Open choices: which time is `timestamp` (mail:
   `receivedDateTime`/`sentDateTime`; events: `start`, which can be in the future, or `observed_at`);
   whether the design doc's observation-payload pattern (`StorageActivityObservation`) needs a mail and an
   event sibling, or raw `data` is enough for now.
2. **Objects** (as OneDrive items): a message or event as an Object keyed by its immutable id, with
   edges to its folder/calendar and conversation. Attachment metadata (name, size, contentType; Graph
   gives no hash) could link to files only by name and size.

Also needed whatever the target:
- Do bodies, `uniqueBody` and `internetMessageHeaders` go into the database, or stay in the raw runs
  with the database holding a pointer (run, line)?
- Calendar: land expanded occurrences (most items), series masters only, or both?
- `@removed` handling: mark, never delete (the OneDrive rule), presumably.
