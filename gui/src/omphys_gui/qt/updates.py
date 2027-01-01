"""When to look for a new version and what to tell of it (ADR 0074, part 2).

Nothing is sent before the user says yes, in the bar of the second or third opening
or in *Preferences*. The check of the day never says why it failed; the one asked for in the
menu *Help* does.
"""

from __future__ import annotations

import datetime
import os
import threading
from collections.abc import Callable, Mapping
from functools import cached_property, partial
from importlib.resources import files

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu

from omphys_gui import __version__
from omphys_gui.qt.update_bar import HowTo, UpdateBar
from omphys_gui.qt.updating import Updating, size_text
from omphys_gui.update import installed as installation
from omphys_gui.update import notice
from omphys_gui.update.install import Offer
from omphys_gui.update.installed import Installed, Way
from omphys_gui.update.versions import is_before_release, is_older
from omphys_runner import RunnerConfig

ADDRESS = "https://github.com/janioanselmo/Omphys/releases/latest/download/omphys-update.json"
OFF_VARIABLE = "OMPHYS_NO_UPDATE_CHECK"
"""Set to anything but ``0``, no version is ever looked for: for a whole laboratory."""

OPENED_KEY = "update/opened"
"""How many times the window was opened, up to the second."""
ASKED_KEY = "update/asked"
"""How many times the question was shown."""
QUESTIONS = 2
"""A question closed without an answer comes back once, and then never again."""
CHECK_KEY = "update/check"
"""The user's choice; not there until it is made."""
LAST_KEY = "update/last"
"""The day of the last check."""
SKIPPED_KEY = "update/skipped"


def omphys_source() -> notice.Source:
    """Return where the list of Omphys is, with the public keys that come in the package."""
    keys = files("omphys_gui.update").joinpath("keys.json").read_text(encoding="utf-8")
    return notice.Source("omphys", ADDRESS, notice.read_keys(keys), "Omphys")


class Updates(QObject):
    """Looks for new versions and shows them in a bar.

    Parameters
    ----------
    bar : UpdateBar
        Where to ask and tell.
    engine : callable, optional
        Returns how the engine is reached now, to say how to update it too.
    updating : Updating, optional
        What installs a new version when asked; without it only the commands are shown.
    busy : callable, optional
        Whether something else has the bar, as the installation of the engine.
    source : Source, optional
        Where the list is; that of Omphys by default.
    installed : Installed, optional
        How the interface was installed; found out by default.
    running : str, optional
        The version in use.
    environ : mapping, optional
        The environment, ``os.environ`` by default.
    """

    _found = Signal(object, object)

    def __init__(
        self,
        bar: UpdateBar,
        engine: Callable[[], RunnerConfig] | None = None,
        *,
        updating: Updating | None = None,
        busy: Callable[[], bool] = lambda: False,
        source: notice.Source | None = None,
        installed: Installed | None = None,
        running: str = __version__,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(bar)
        self._bar = bar
        self._engine = engine
        self._updating = updating
        self._busy = busy
        self._source = omphys_source() if source is None else source
        self._given = installed
        self._running = running
        self._off = notice.turned_off(os.environ if environ is None else environ, OFF_VARIABLE)
        self._looking = False
        self._by_hand = False
        self._found.connect(self._show)
        bar.answered.connect(self.choose)
        bar.skipped.connect(lambda version: _store(SKIPPED_KEY, version))

    @cached_property
    def _installed(self) -> Installed:
        """How the interface was installed: looked for when needed, as it reads many files."""
        return installation.look() if self._given is None else self._given

    # ------------------------------------------------------------------ what starts a check
    def start(self) -> None:
        """Ask, in the second opening and perhaps the third, or make the check of the day.

        Call it once, after the window is shown; it does not wait for the network.
        """
        if not self._bar.window().isVisible() or self.refusal():
            return  # closed meanwhile, or nothing to look for
        opened = min(_number(OPENED_KEY) + 1, 2)
        _store(OPENED_KEY, opened)
        if _stored(CHECK_KEY):
            self._daily()
        elif opened == 2 and (asked := _number(ASKED_KEY)) < QUESTIONS:
            _store(ASKED_KEY, asked + 1)
            self._bar.ask()

    def choose(self, on: bool) -> None:
        """Turn the check of the day on or off, and make it now if it is due."""
        _store(CHECK_KEY, "true" if on else "false")
        if self._bar.asking:
            self._bar.close_bar()
        if on:
            self._daily()

    def check_now(self) -> None:
        """Look for a new version because the user asked, and say what came of it."""
        if self._working:
            return  # the bar says so
        refusal = self.refusal()
        if refusal:
            self._bar.say(refusal)
            return
        self._bar.say(self.tr("Looking for a new version..."), waiting=True)
        self._by_hand = True
        self._look()

    @property
    def daily(self) -> bool:
        """Whether the user wants the check of the day; another window may have changed it."""
        return _stored(CHECK_KEY) == "true"

    def add_to_menu(self, menu: QMenu) -> None:
        """Add the check to the menu *Help*."""
        now = QAction(self.tr("Check for &updates"), menu)
        now.triggered.connect(lambda _checked=False: self.check_now())
        menu.aboutToShow.connect(lambda: now.setEnabled(not self._working))
        menu.addAction(now)

    @property
    def _working(self) -> bool:
        return self._busy() or (self._updating is not None and self._updating.working)

    def refusal(self) -> str:
        """Say why no version can be looked for here, or nothing."""
        if self._off:
            return self.tr(
                "The checks for new versions are turned off on this computer ({0})."
            ).format(OFF_VARIABLE)
        if self._installed.way is Way.SOURCE:
            return self.tr("This Omphys runs from its source code: update it there.")
        if not self._source.keys:
            return self.tr(
                "This version cannot check for new ones: it has no key to tell a list of Omphys "
                "from a false one."
            )
        return ""

    def _daily(self) -> None:
        if self.daily and notice.is_due(_stored(LAST_KEY), _today()):
            self._look()

    def _look(self) -> None:
        if self._looking:
            return
        self._looking = True
        _store(LAST_KEY, _today().isoformat())  # before it: a check that fails counts too
        # A daemon: the program closes without waiting for the network.
        threading.Thread(target=self._read, name="omphys-update", daemon=True).start()

    def _read(self) -> None:
        found: notice.Release | notice.NoticeError
        try:
            found = notice.latest(self._source)
        except notice.NoticeError as error:
            found = error
        offer = None
        if self._updating is not None and isinstance(found, notice.Release) and self._news(found):
            offer = self._updating.offered(found)  # it may ask WSL, so not in the window
        try:
            self._found.emit(found, offer)
        except RuntimeError:  # the window went away meanwhile
            return

    # ------------------------------------------------------------------ what is told
    def _news(self, release: notice.Release) -> bool:
        """Whether to tell of a version: a newer one, not skipped unless the user asked."""
        return self._is_newer(release) and (
            self._by_hand or release.version != _stored(SKIPPED_KEY)
        )

    def _is_newer(self, release: notice.Release) -> bool:
        """Whether a version may be offered here.

        Never a candidate: GitHub does not give one as the latest version, and if it were
        published as such by mistake, nobody is to get it.
        """
        return is_older(self._running, release.version) and not is_before_release(release.version)

    def _show(self, found: notice.Release | notice.NoticeError, offer: Offer | None) -> None:
        news = isinstance(found, notice.Release) and self._news(found)
        by_hand, self._by_hand, self._looking = self._by_hand, False, False
        if self._working:
            return  # an update began while it looked
        if isinstance(found, notice.NoticeError):
            if by_hand:
                self._bar.say(self._why(found))
        elif not self._is_newer(found):
            if by_hand:
                self._bar.say(
                    self.tr("You have the latest version, Omphys {0}.").format(self._running)
                )
        elif news:
            self._bar.offer(
                found.version,
                self._running,
                found.notes,
                [self._what_the_button_does(offer)] if offer is not None else self._how(found),
                corrects=found.corrects_results,
                update=self._button(offer),
            )

    def _button(self, offer: Offer | None) -> Callable[[], None] | None:
        if self._updating is None or offer is None:
            return None
        return partial(self._updating.begin, offer, self._source.tls)

    def _what_the_button_does(self, offer: Offer) -> HowTo:
        files = [offer.interface] + ([offer.engine] if offer.engine is not None else [])
        return HowTo(
            self.tr(
                "Update downloads {0} and installs the new version while you work. Then it opens "
                "in place of this one, which is removed."
            ).format(size_text(sum(file.size for file in files)))
        )

    def _why(self, error: notice.NoticeError) -> str:
        if isinstance(error, notice.NoListError):
            return self.tr("The latest version on GitHub has no list of files to check.")
        if isinstance(error, notice.UnreachableError):
            text = self.tr("The list of the latest version did not come ({0}). Try again later.")
        elif isinstance(error, notice.SignatureError):
            text = self.tr(
                "The list of the latest version was refused, because its signature is not right "
                "({0}). Nothing was changed. If it happens again, report it."
            )
        else:
            text = self.tr(
                "The list of the latest version cannot be read by this one ({0}). "
                "See the releases of Omphys on GitHub."
            )
        return text.format(error)

    def _how(self, release: notice.Release) -> list[HowTo]:
        """Return how to update the interface and, if it is known, the engine."""
        here = self._installed
        lines = []
        if here.way is Way.INSTALLER:
            system = installation.this_system()
            file = release.file(system, "interface", "all")
            if system.startswith("windows"):
                text = self.tr(
                    "Install the new version beside this one. When it opens, it offers to remove "
                    "this one."
                )
            else:
                text = self.tr(
                    "Install the new version beside this one. Once it opens, remove this one, in "
                    "{0}; first save elsewhere any file of yours in that folder."
                ).format(here.folder)
            lines.append(HowTo(text, download=file.url if file is not None else release.notes))
        elif here.command:
            lines.append(
                HowTo(
                    self.tr("Close Omphys and update it where it is installed, {0}:").format(
                        here.folder
                    ),
                    here.command,
                )
            )
        engine = self._engine() if self._engine is not None else None
        if engine is None:
            return lines
        if engine.mode == "docker" and engine.docker_image.startswith(installation.IMAGE):
            lines.append(
                HowTo(
                    self.tr(
                        "The engine runs in Docker: get the new image, then choose it in "
                        "Edit, Preferences, Engine:"
                    ),
                    installation.image_command(release.version),
                )
            )
        elif engine.mode == "wsl" or (engine.mode == "native" and here.way is not Way.INSTALLER):
            lines.append(HowTo(self.tr("Update the engine to the same version too.")))
        return lines


def _today() -> datetime.date:
    return datetime.datetime.now().astimezone().date()


def _stored(key: str) -> str:
    settings = QSettings()
    settings.sync()  # another window may have written
    return str(settings.value(key, ""))


def _number(key: str) -> int:
    text = _stored(key)
    return int(text) if text.isdecimal() else 0


def _store(key: str, value: object) -> None:
    settings = QSettings()
    settings.setValue(key, value)
    settings.sync()
