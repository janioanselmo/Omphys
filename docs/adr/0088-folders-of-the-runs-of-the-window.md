# ADR 0088: The window keeps the run before the latest, and a failed run spoils no results

- **Status:** Accepted (2026-12-31, by the author)
- **Date:** 2026-12-31
- **Ticket:** `GUI_COMPARE_RUNS`
- **Relates to:** ADR 0036 (interface), ADR 0078 (check of the mesh)

## Context

A run goes to `results/<model>`, over what is there. The engine writes the fields as it solves and the
manifest at the end. So:

- the run before is lost as soon as the next one begins, and the two cannot be compared;
- a run that fails, or is stopped, in the middle of the solution leaves the **old manifest beside new,
  incomplete fields**. Opened again, the results look whole and are not.

The second was measured with the engine (`ramped_wall`, 12 000 steps in place of 120, stopped at the step 1380): the
manifest and the `.pvd` were still those of the first run, so what the list called 240 s was the new field at
2.4 s.

## Decision

The window asks the engine for each run in a folder apart (`-o`), and gives it its place only if it
ended well. The engine and the model file do not change.

| Folder | What it has |
| --- | --- |
| `results/<model>` | the latest run, where it always was |
| `results/<model>_previous` | the one before it, whole |
| `results/<model>_running` | the one going on; it goes if it fails or is stopped |
| `results/<model>_replaced` | for a moment, the run that leaves its place |

**The change of place** is made of changes of name, without copies: the latest becomes `_replaced`, the new
one becomes the latest, what no run wrote passes to it, the old `_previous` is removed, and `_replaced`
becomes `_previous`. The good results are whole at every step. A record in each folder
(`window_run.json`), written before its name changes, says which run it is, so a change that a crash
stopped is ended when the model is opened or run again.

**The same calculation again** (only probes, outputs, views or texts changed) takes the place of the latest and
leaves the previous one there; otherwise adding a probe would end the comparison. The manifests tell it:
the model without those sections, the version of Omphys and of the modules, and the hashes of the files.

**Never removed:** a folder without the record, or whose run is not the one in its record (a model that is
really called `fin_previous`): the next free name is used. Of a run that ended only the files that its
manifest lists are removed; a report or the points of a sweep pass to the latest run.

**In use.** Windows does not rename a folder with an open file. The window tries for 5 s, in a thread; then the new results
are shown from `_running`, the log says so, and the change is tried again later.

**Two windows** with the same model use `_running` and `_running_2`. Locks in a folder of the program, which the
system frees when a window ends, tell a run going on from one that was left. One left without an end is removed
after a day only, because its engine may have outlived the window.

**Disk.** About twice the space, three times during the run. If the free space is under twice the size
of the latest run, the previous one is removed first; if that is not enough, the run goes over the
latest, as before, and the window says so.

**The record keeps the text of the model as it was run.** The manifest has only resolved values, where one parameter
used in seven fins looks like seven changes.

## What does not change

- `omphys run` writes to `results/<model>` or to `-o`, over what is there: scripts count on it.
- Sweeps and studies go on in their own folder, because they take up the points already solved there.
- The check of the mesh keeps its own folder and mark.

## Alternatives

- **Copy the results before a run:** simple, but slow and in need of room for gigabytes, and a failed run would
  still spoil the latest.
- **A folder with the date for each run:** fills the disk, needs a list, names and cleaning, and moves the results from
  where scripts and people look for them.
- **Have the engine write the manifest first, or remove the old one at the start:** solves the second problem, not the
  first, and changes the command line. Whether `omphys run` should do it is left open.

## Consequences

- A folder that the user opened from `_previous` changes at the next run of the model.
- With no room, or when `results/<model>` is a link to another disk, a failed run still spoils the results, as it does in
  the command line.

## Addendum: `omphys run` sets the old manifest aside (2027-01-01, by the author)

Left open above, and decided in ticket `STALE_MANIFEST`. When the solution begins, `manifest.json` of the run before
becomes `manifest_old.json`; writing the new manifest, at the end, removes it. A run that fails or is stopped leaves no
manifest beside fields that are not its own, and a point of a sweep left like that is solved again.

- **Not before the mesh:** a model with an error, or that cannot be meshed, touches no field, so the results there stay whole.
- **Renamed, not removed:** it still says what the folder had.
- If the system refuses the change of name, the run warns and goes on, as it did before.
- What the command line writes, and where, does not change. The window keeps its own folders, and when it must run over the
  latest results it is now protected in the same way.
