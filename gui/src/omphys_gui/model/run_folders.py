"""The folders of the runs of a model: the one shown, the one before it and the one going on.

The engine writes over the results that are there, so a run that failed or was stopped left the
manifest of the run before beside fields that are not its own. The window asks for each run in a
folder apart, and only a run that ended well takes the place of the one shown (ADR 0088):

- ``results/<model>``: the latest run, where it always was;
- ``results/<model>_previous``: the one before it, whole;
- ``results/<model>_running``: the one going on;
- ``results/<model>_replaced``: for a moment, the one that leaves its place.

Folders only change names. Each has a :data:`RECORD` that says which it is, written before the
name changes, so :meth:`RunFolders.recover` can end what a crash left half done. Nothing is removed
by its name alone: only folders with a record, and of a run that ended only the files that its
manifest lists. What else is there, as a report that the user kept, passes to the latest run.

Two windows may run the same model: the system frees the locks of a window when it ends, however it
ends. They are in a folder of the program, not in that of the user.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any

from omphys_gui.model.recovery import Slot, take_slot
from omphys_gui.model.results import MANIFEST_FILE
from omphys_gui.model.safe_write import write_whole

RECORD = "window_run.json"
"""What the window writes in the folder of a run of its own."""

FORMAT = 1
RESULTS = "results"
"""The folder of the engine, beside the model."""

ABANDONED_S = 86400.0
"""An engine may outlive its window: a run without an end is removed only after so long."""

_PLAIN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
"""The names that the engine takes: with another, the folder could be outside the results."""

_ROOM = 2
"""Free space asked for, in times the size of the latest run."""

_NOT_SOLVED = frozenset(
    (
        "schema_version",
        "schemas",
        "name",
        "description",
        "sweep",
        "probes",
        "output",
        "verification",
        "views",
    )
)
"""Sections of a model that do not change the fields it gives."""

_INPUTS = ("model", "geometry", "library_materials", "coupling_data", "provenance", "parameters")
"""Entries of a manifest whose files are not results."""


class State(Enum):
    """Which run a folder has."""

    RUNNING = "running"
    NOW = "now"
    LEAVING = "leaving"
    PREVIOUS = "previous"


class NotKept(Enum):
    """Why a run goes straight to the folder of the latest one."""

    NO_ROOM = "no room"
    LINK = "link"
    """The folder is a link to another: a change of names would leave the user's choice."""
    CANNOT = "cannot"
    """The folders cannot be made."""


_STATES = {
    "running": (State.RUNNING,),
    "replaced": (State.LEAVING,),
    "previous": (State.PREVIOUS, State.LEAVING),  # with its new name, and not yet its state
}
"""What the record of a folder says, by the end of its name."""


@dataclass(frozen=True, slots=True)
class Record:
    """What the window writes down about a run.

    Parameters
    ----------
    model : str
        The name of the model.
    state : State
        Which run it is.
    text : str, optional
        The text of the file of the model as it was run.
    started : str, optional
        When the run started, as its manifest has it: another run in the same folder, by the
        command line, has another.
    followed_by : str, optional
        When the run that took its place started.
    keep : bool, optional
        Of a run that leaves its place, whether it stays as the previous one.
    """

    model: str
    state: State
    text: str = ""
    started: str = ""
    followed_by: str = ""
    keep: bool = False


@dataclass(frozen=True, slots=True)
class Running:
    """A run going on in a folder apart.

    Parameters
    ----------
    folder : Path
        Its folder.
    slot : Slot
        Its lock.
    """

    folder: Path
    slot: Slot


class RunFolders:
    """The folders of the runs of one model.

    Parameters
    ----------
    base : Path
        The folder of the model.
    model : str
        Its name, which the engine gives to the folder of the results.
    locks : Path
        A folder of the program, for the locks.
    tries, pause : int and float, optional
        How many times a change of name is tried, and the seconds between two of them: on Windows
        a folder with an open file (an antivirus, one that synchronises, the engine that has just
        ended) keeps its name.
    """

    def __init__(
        self, base: Path, model: str, locks: Path, *, tries: int = 25, pause: float = 0.2
    ) -> None:
        self.results = base.absolute() / RESULTS
        self.model = model
        self.now = self.results / model
        self._locks = locks
        self._tries, self._pause = tries, pause

    # ------------------------------------------------------------------ a run
    def begin(self, text: str) -> Running | NotKept:
        """Make the folder of a new run, or say why it goes straight to that of the latest.

        Without room for one more run beside the latest and the one before, the one before goes:
        :meth:`recover` removes it. This only changes names and is quick.
        """
        if _PLAIN_NAME.fullmatch(self.model) is None:  # the engine will refuse it, by its line
            return NotKept.CANNOT
        try:
            if _is_link(self.now):
                return NotKept.LINK
            if not self._room():
                return NotKept.NO_ROOM
            self.results.mkdir(parents=True, exist_ok=True)
            for folder in self._names("running"):
                slot = None if os.path.lexists(folder) else self._lock(folder)
                if slot is None:  # of another window, or left by one
                    continue
                try:
                    folder.mkdir()
                    _write(folder, Record(self.model, State.RUNNING, text))
                except FileExistsError:
                    slot.remove()
                    continue
                except OSError:
                    with contextlib.suppress(OSError):
                        folder.rmdir()
                    slot.remove()
                    raise
                return Running(folder, slot)
        except OSError:
            pass
        return NotKept.CANNOT

    def finish(self, run: Running) -> Path:
        """Put a run that ended well in the place of the latest, and return where it is.

        That is its own folder still when another program does not let the names change: nothing is
        lost, and :meth:`recover` tries again later.
        """
        folder = run.folder
        try:
            with self._alone() as alone:
                if alone:
                    with contextlib.suppress(OSError):
                        self._settle()
                    self._recover_runs()
                    self._place(run.folder)
                    folder = self.now
                    self._settle()
        except OSError:
            if folder is run.folder:
                self._forget_older(folder)
        finally:
            run.slot.remove()
        return folder

    def discard(self, run: Running) -> None:
        """Remove a run that failed or was stopped; the others stay as they were."""
        for left in reversed(range(self._tries)):
            with contextlib.suppress(OSError):
                self._clear(run.folder)
            if not left or not run.folder.exists():
                break
            time.sleep(self._pause)
        run.slot.remove()

    def recover(self) -> bool:
        """End what was left half done, by a crash or in use; return whether the latest changed."""
        if not self.left_over():
            return False
        before = _started(self.now)
        with contextlib.suppress(OSError), self._alone() as alone:
            if alone:
                self._settle()
                self._recover_runs()
        return _started(self.now) != before

    def left_over(self) -> bool:
        """Whether there may be something to recover (quick: no lock is taken)."""
        return bool(self._ours("replaced") or self._ours("running"))

    # ------------------------------------------------------------------ the one before
    def before(self, folder: Path) -> Path | None:
        """Return the folder of the run before the one in a folder, if it is known."""
        if folder == self.now:
            return self.previous()
        record = read_record(folder)
        if record is None or record.model != self.model or record.state is not State.RUNNING:
            return None
        return self.now if _started(self.now) else None  # it could not take its place

    def previous(self) -> Path | None:
        """Return the folder of the run that the latest one took the place of, if it was kept.

        ``None`` too when another run, by the command line, has written over either.
        """
        now = _started(self.now)
        for folder in self._ours("previous"):
            record = read_record(folder)
            if record is None:  # another window has just changed it
                continue
            if now and record.followed_by == now and _started(folder) == record.started:
                return folder
        return None

    # ------------------------------------------------------------------ the names
    def _names(self, kind: str) -> Iterator[Path]:
        for number in range(1, 1000):
            yield self.results / f"{self.model}_{kind}{'' if number == 1 else f'_{number}'}"

    def _free(self, kind: str) -> Path:
        for folder in self._names(kind):
            if not os.path.lexists(folder):
                return folder
        raise FileExistsError(self.results / f"{self.model}_{kind}")

    def _ours(self, kind: str) -> list[Path]:
        """Return the folders of a kind that the window made; one of the user's is passed over."""
        name = re.compile(rf"{re.escape(self.model)}_{kind}(?:_(\d+))?")
        try:
            there = [(name.fullmatch(item.name), item) for item in self.results.iterdir()]
        except OSError:  # nothing was ever run
            return []
        numbered = sorted((int(found[1] or 1), item) for found, item in there if found)
        return [item for _, item in numbered if self._made_here(item, _STATES[kind])]

    def _made_here(self, folder: Path, states: Collection[State]) -> bool:
        record = None if _is_link(folder) else read_record(folder)
        if record is None or record.model != self.model or record.state not in states:
            return False
        # Else a model of that name was run there since.
        return not record.started or _started(folder) in ("", record.started)

    def _lock(self, folder: Path) -> Slot | None:
        self._locks.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = os.path.normcase(folder)
        return take_slot(self._locks / hashlib.sha256(name.encode("utf-8", "replace")).hexdigest())

    @contextmanager
    def _alone(self) -> Iterator[bool]:
        """Change the names one window at a time; ``False`` if another one takes too long."""
        slot = None
        for left in reversed(range(self._tries)):
            slot = self._lock(self.now)
            if slot is not None or not left:
                break
            time.sleep(self._pause)
        try:
            yield slot is not None
        finally:
            if slot is not None:
                slot.remove()

    def _rename(self, old: Path, new: Path) -> None:
        for left in reversed(range(self._tries)):
            try:
                old.rename(new)
            except PermissionError:
                if not left:
                    raise
                time.sleep(self._pause)
            else:
                return

    # ------------------------------------------------------------------ the changes of place
    def _place(self, new: Path) -> None:
        """Give a run that ended the place of the latest one.

        Raises
        ------
        OSError
            If the names cannot change: both runs are where they were.
        """
        manifest, record = read_manifest(new), read_record(new)
        if manifest is None or record is None:
            raise FileNotFoundError(new / MANIFEST_FILE)
        started = str(manifest.get("started") or "")
        _write(new, replace(record, started=started))
        if self.now.exists():
            old, had = read_manifest(self.now), read_record(self.now)
            when = str(old.get("started") or "") if old is not None else ""
            text = had.text if had is not None and had.started == when else ""
            keep = old is not None and not same_calculation(old, manifest)
            leaving = Record(self.model, State.LEAVING, text, when, started, keep)
            aside = self._free("replaced")
            _write(self.now, leaving)
            try:
                self._rename(self.now, aside)
            except OSError:
                self._as_latest(self.now, leaving)
                raise
            try:
                self._rename(new, self.now)
            except OSError:
                self._rename(aside, self.now)
                self._as_latest(self.now, leaving)
                raise
        else:
            self._rename(new, self.now)
        self._as_latest(self.now, replace(record, started=started))

    def _as_latest(self, folder: Path, record: Record) -> None:
        with contextlib.suppress(OSError):  # its place says it too
            _write(folder, replace(record, state=State.NOW, followed_by="", keep=False))
        _name_the_folder(folder, self.model)

    def _settle(self) -> None:
        """End with a run that left its place: it becomes the previous one, or goes."""
        for aside in self._ours("replaced"):
            record = read_record(aside)
            assert record is not None
            # Without a latest run, it stopped between the two names.
            if not self.now.exists() and not self._place_that_of(record.followed_by):
                self._rename(aside, self.now)
                self._as_latest(self.now, record)
                continue
            self._pass_on(aside)
            if record.keep:
                for old in self._ours("previous"):
                    with contextlib.suppress(OSError):  # in use: the next time
                        _remove(old)
                folder = self._free("previous")
                self._rename(aside, folder)
                _write(folder, replace(record, state=State.PREVIOUS))
                _name_the_folder(folder, self.model)
                continue
            for old in self._ours("previous"):  # the same calculation again
                before = read_record(old)
                if before is not None and before.followed_by == record.started:
                    _write(old, replace(before, followed_by=record.followed_by))
            _remove(aside, also=_written(self.now))

    def _place_that_of(self, started: str) -> bool:
        """Put in the empty place the run that was about to take it, if it is there."""
        for folder in self._ours("running"):
            if started and _started(folder) == started:
                self._place(folder)
                return True
        return False

    def _pass_on(self, aside: Path) -> None:
        """Give the latest run what no run wrote: reports, notes, the points of a sweep."""
        written = _written(aside) | _written(self.now)
        for item in list(aside.iterdir()):
            target = self.now / item.name
            if item.name not in written and not os.path.lexists(target):
                with contextlib.suppress(OSError):  # in use: it stays with its run
                    item.rename(target)

    def _recover_runs(self) -> None:
        """Place the runs that ended and could not be, and remove those that never will."""
        for folder in self._ours("running"):
            slot = self._lock(folder)
            if slot is None:  # it is going on
                continue
            try:
                ended = _finished(folder)
                if ended and ended > _finished(self.now):
                    self._place(folder)
                    self._settle()
                elif ended or time.time() - _last_written(folder) > ABANDONED_S:
                    self._clear(folder)
            except OSError:
                pass  # in use: another time
            finally:
                slot.remove()

    def _forget_older(self, latest: Path) -> None:
        """Remove the other runs that could not take their place, not to fill the disk."""
        for folder in self._ours("running"):
            slot = self._lock(folder) if folder != latest and _finished(folder) else None
            if slot is not None:
                with contextlib.suppress(OSError):
                    self._clear(folder)
                slot.remove()

    def _clear(self, folder: Path) -> None:
        """Remove a folder of a run going on, which the window made empty."""
        record = read_record(folder)
        if record is None or record.state is not State.RUNNING or _is_link(folder):
            return
        for item in folder.iterdir():
            if item.name != RECORD:  # it goes last: what is left is known the next time
                _delete(item)
        (folder / RECORD).unlink()
        folder.rmdir()

    def _room(self) -> bool:
        """Whether there is room for the new run; the one before the latest goes to make it."""
        needed = _ROOM * _size(self.now)
        if not needed:
            return True
        free = shutil.disk_usage(self.now).free
        if free >= needed:
            return True
        for old in self._ours("previous"):
            record = read_record(old)
            if record is None:  # another window has just changed it
                continue
            size = _size(old)
            aside = self._free("replaced")
            _write(old, replace(record, state=State.LEAVING, keep=False))
            try:
                old.rename(aside)
            except OSError:
                _write(old, record)
                continue
            free += size
        return free >= needed


# --------------------------------------------------------------------------- what a folder has


def read_record(folder: Path) -> Record | None:
    """Return what the window wrote down about the run in a folder; ``None`` if it is not its."""
    try:
        data: Any = json.loads((folder / RECORD).read_bytes())
        if data["format"] != FORMAT:
            return None
        return Record(
            model=str(data["model"]),
            state=State(data["state"]),
            text=str(data["text"]),
            started=str(data["started"]),
            followed_by=str(data["followed_by"]),
            keep=data["keep"] is True,
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(folder: Path, record: Record) -> None:
    data = {
        "format": FORMAT,
        "note": "Written by the Omphys window, to know this run.",
        "model": record.model,
        "state": record.state.value,
        "started": record.started,
        "followed_by": record.followed_by,
        "keep": record.keep,
        "text": record.text,
    }
    write_whole(folder / RECORD, (json.dumps(data, indent=2) + "\n").encode("ascii"))


def read_manifest(folder: Path) -> dict[str, Any] | None:
    """Return the manifest of a run; ``None`` if there is none whole."""
    try:
        data: Any = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _started(folder: Path) -> str:
    return str((read_manifest(folder) or {}).get("started") or "")


def _finished(folder: Path) -> str:
    """Return when a run ended, in UTC and as text that sorts; empty if it did not."""
    return str((read_manifest(folder) or {}).get("finished") or "")


def _last_written(folder: Path) -> float:
    return max((item.lstat().st_mtime for item in (folder, *folder.iterdir())), default=0.0)


def _written(folder: Path) -> set[str]:
    """Return the names of what a run wrote in its folder."""
    manifest = read_manifest(folder) or {}
    names = {_name(file) for file in manifest.get("files") or ()}
    return (names | {MANIFEST_FILE, RECORD}) - {"", ".", ".."}


def _name(file: object) -> str:
    return str(file).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _size(folder: Path) -> int:
    total = 0
    for name in _written(folder):
        path = folder / name
        with contextlib.suppress(OSError):
            files = path.rglob("*") if path.is_dir() else (path,)
            total += sum(file.stat().st_size for file in files)
    return total


def _is_link(folder: Path) -> bool:
    return folder.is_symlink() or folder.is_junction()


def _delete(item: Path) -> None:
    if item.is_dir() and not _is_link(item):
        shutil.rmtree(item)
    else:
        item.unlink(missing_ok=True)


def _remove(folder: Path, also: Collection[str] = ()) -> None:
    """Remove a run that ended: what it wrote, and the folder if nothing else is there."""
    names = _written(folder) | set(also)
    for name in names - {MANIFEST_FILE, RECORD}:
        _delete(folder / name)
    for name in (MANIFEST_FILE, RECORD):  # last: until here it is still known the next time
        (folder / name).unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


def _name_the_folder(folder: Path, model: str) -> None:
    """Have the manifest of a run name its files in the folder where they are now."""
    manifest = read_manifest(folder)
    if manifest is None:
        return
    written = _written(folder)

    def moved(value: Any) -> Any:
        if isinstance(value, str) and _name(value) in written:
            parts = value.replace("\\", "/").split("/")
            if len(parts) > 1 and parts[-2].startswith(model):
                start = len(value) - len(parts[-1]) - 1 - len(parts[-2])
                return value[:start] + folder.name + value[start + len(parts[-2]) :]
        if isinstance(value, list):
            return [moved(item) for item in value]
        if isinstance(value, dict):
            return {key: moved(item) for key, item in value.items()}
        return value

    new = {key: value if key in _INPUTS else moved(value) for key, value in manifest.items()}
    if new != manifest:
        text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
        with contextlib.suppress(OSError):  # they are found by their names too
            write_whole(folder / MANIFEST_FILE, text.encode("utf-8"))


# --------------------------------------------------------------------------- the same run again


def same_calculation(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two runs solved the same: only probes, outputs or views may be others.

    A run of before the manifest kept its model is not known to be the same as any.
    """
    first, second = _solved(one), _solved(other)
    return first is not None and first == second


def _solved(manifest: Mapping[str, Any]) -> tuple[Any, ...] | None:
    content = _mapping(manifest.get("model")).get("content")
    if not isinstance(content, Mapping):
        return None
    geometry = _mapping(manifest.get("geometry"))
    return (
        {key: value for key, value in content.items() if key not in _NOT_SOLVED},
        manifest.get("omphys_version"),
        manifest.get("provenance"),
        [_hashes(geometry), _hashes(geometry.get("files")), _hashes(geometry.get("data_files"))],
        [_hashes(manifest.get(key)) for key in ("library_materials", "coupling_data")],
    )


def _hashes(entries: Any) -> Any:
    """Return the hashes of the files in an entry of a manifest."""
    if isinstance(entries, Mapping):
        if "sha256" in entries:
            return entries["sha256"]
        return {key: _hashes(value) for key, value in entries.items() if _has_hash(value)}
    return [_hashes(item) for item in entries] if isinstance(entries, list) else None


def _has_hash(value: Any) -> bool:
    return isinstance(value, Mapping) and "sha256" in value


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
