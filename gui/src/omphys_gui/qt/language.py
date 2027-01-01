"""The language of the interface in Qt: its translator and the choice of the user (ADR 0073)."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QSettings, QTranslator
from PySide6.QtWidgets import QWidget

from omphys_gui.model import language

LANGUAGE_KEY = "view/language"


class Translator(QTranslator):
    """Gives Qt's ``tr()`` the texts of :mod:`omphys_gui.model.language`."""

    def isEmpty(self) -> bool:  # noqa: N802 (Qt's name)
        """Say that there are texts: Qt does not install an empty translator."""
        return False

    def translate(
        self,
        context: str,
        source: str,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str:
        """Return a text in the language in use; nothing leaves it to Qt's own, or in English."""
        return language.translation(source) or None  # type: ignore[return-value]


def stored() -> str:
    """Return the choice made in *Preferences*."""
    return str(QSettings().value(LANGUAGE_KEY, language.SYSTEM))


def install(app: QCoreApplication) -> None:
    """Show the interface in the chosen language; call it before making any window.

    The way of writing numbers does not follow it: ``QLocale`` stays as the system has it.
    """
    chosen = language.choose(stored(), QLocale.system().uiLanguages())
    language.use(chosen)
    if chosen == language.ENGLISH:
        return
    qt_texts = QTranslator(app)  # of Qt's own dialogs: Cancel, Save...
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if qt_texts.load(f"qtbase_{chosen}", folder):
        app.installTranslator(qt_texts)
    app.installTranslator(Translator(app))  # the last installed is asked first


def names(window: QWidget) -> tuple[tuple[str, str], ...]:
    """Return the languages to choose from, that of the system first: the code and the name."""
    found = [(language.SYSTEM, window.tr("System"))]
    for code, name in language.LANGUAGES.items():
        unfinished = window.tr("{0} (translation in progress)").format(name)
        found.append((code, unfinished if code in language.INCOMPLETE else name))
    return tuple(found)


def store(code: str) -> None:
    """Keep the choice for the next time the program is opened."""
    QSettings().setValue(LANGUAGE_KEY, code)
