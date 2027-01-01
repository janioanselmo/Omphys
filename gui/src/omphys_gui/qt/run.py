"""Engine settings, engine check and runs with progress and abort (ADR 0036 M1 PR 10)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.run import (
    EngineCheck,
    EngineSettings,
    check_engine,
    default_jobs,
    most_jobs,
    runner_config,
)
from omphys_gui.qt.numbers import WholeBox
from omphys_runner import EngineRun, RunnerConfig
from omphys_runner.engine import MODES
from omphys_runner.engine_file import EngineFile


class RunWorker(QObject):
    """Run the engine through :class:`omphys_runner.EngineRun` in a thread.

    Signals
    -------
    item(object)
        A progress event or an output line, in the GUI thread.
    finished(object)
        The :class:`omphys_runner.RunOutcome`.
    failed(str)
        Why the run could not be started or followed.
    """

    item = Signal(object)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._run: EngineRun | None = None
        self.cancelled = False

    @property
    def running(self) -> bool:
        """Whether a run is going on."""
        return self._run is not None and self._run.running

    def start(
        self,
        config: RunnerConfig,
        arguments: Sequence[str],
        working_dir: str,
        *,
        processes: int = 1,
        popen: Callable[..., Any] | None = None,
    ) -> tuple[str, ...]:
        """Start a run; return its command (for the log).

        Raises
        ------
        ValueError
            If the configuration cannot give a command.
        """
        self.cancelled = False
        self._run = EngineRun(config, arguments, working_dir, processes=processes, popen=popen)
        run = self._run
        threading.Thread(
            target=self._follow, args=(run,), name="omphys-gui-run", daemon=True
        ).start()
        return tuple(run.command)

    def cancel(self) -> None:
        """Stop the run and its whole process tree (MPI ranks included)."""
        if self._run is not None:
            self.cancelled = True
            self._run.cancel()

    def wait(self, timeout: float) -> bool:
        """Wait for a run that was stopped; return whether it has ended."""
        if self._run is None:
            return True
        try:
            self._run.wait(timeout)
        except Exception:  # noqa: BLE001 (it goes on, or how it failed: the caller cannot help)
            return not self._run.running
        return True

    def _follow(self, run: EngineRun) -> None:
        try:
            for item in run:
                self.item.emit(item)
            outcome = run.wait()
        except Exception as error:  # noqa: BLE001 (shown to the user, never raised in a thread)
            self.failed.emit(f"{type(error).__name__}: {error}")
            return
        self.finished.emit(outcome)


class CheckWorker(QObject):
    """Run the engine check in a thread (a first WSL or Docker start takes a while)."""

    checked = Signal(object)

    def start(self, config: RunnerConfig, working_dir: str, gui_version: str) -> None:
        """Start the check; ``checked`` follows with an :class:`EngineCheck`."""

        def work() -> None:
            self.checked.emit(check_engine(config, working_dir, gui_version))

        threading.Thread(target=work, name="omphys-gui-check", daemon=True).start()


class EngineDialog(QDialog):
    """Engine settings: the engine file, or the mode and programs by hand; and a check.

    Parameters
    ----------
    settings : EngineSettings
        The settings to show.
    engine : EngineFile or None
        The engine file an installer wrote, if any.
    working_dir : str
        A folder the engine can see, for the check.
    """

    def __init__(
        self,
        settings: EngineSettings,
        engine: EngineFile | None,
        working_dir: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Engine settings"))
        self._engine = engine
        self._working_dir = working_dir
        found = (
            self.tr("{0} engine, Omphys {1} ({2})").format(
                engine.mode, engine.version, engine.path
            )
            if engine is not None
            else self.tr("no engine file found (no installer ran)")
        )
        self.use_engine_file = QCheckBox(self.tr("Use the engine file: {0}").format(found), self)
        self.use_engine_file.setChecked(settings.use_engine_file and engine is not None)
        self.use_engine_file.setEnabled(engine is not None)
        self.mode = QComboBox(self)
        self.mode.addItems(list(MODES))
        self.mode.setCurrentText(settings.mode)
        self.executable = QLineEdit(settings.executable, self)
        self.wsl_distribution = QLineEdit(settings.wsl_distribution, self)
        self.wsl_distribution.setPlaceholderText(self.tr("default distribution"))
        self.micromamba = QLineEdit(settings.micromamba, self)
        self.micromamba.setPlaceholderText(self.tr("none: run the command directly"))
        self.environment = QLineEdit(settings.environment, self)
        self.docker_image = QLineEdit(settings.docker_image, self)
        self.processes = WholeBox(self)
        self.processes.setRange(1, 256)
        self.processes.setValue(settings.processes)
        self.processes.setToolTip(self.tr("MPI processes of a run (mpirun -n N); 1: serial"))
        self.jobs = WholeBox(self)
        self.jobs.setRange(0, most_jobs())
        self.jobs.setSpecialValueText(self.tr("automatic ({0})").format(default_jobs()))
        self.jobs.setValue(settings.jobs)
        self.jobs.setToolTip(
            self.tr(
                "Points of a sweep solved at the same time (--jobs): each takes a core and its "
                "own memory. At most {0} here, the machine's cores. Choose 1 for large models. "
                "More than one point at once is solved without MPI."
            ).format(most_jobs())
        )
        self.check_button = QPushButton(self.tr("&Check engine"), self)
        self.check_button.clicked.connect(self.check)
        self.check_result = QLabel(self)
        self.check_result.setWordWrap(True)
        self._checker = CheckWorker(self)
        self._checker.checked.connect(self._checked)
        self.last_check: EngineCheck | None = None

        form = QFormLayout()
        form.addRow(self.use_engine_file)
        for label, widget in (
            (self.tr("Mode"), self.mode),
            (self.tr("Omphys command"), self.executable),
            (self.tr("WSL distribution"), self.wsl_distribution),
            (self.tr("micromamba (WSL)"), self.micromamba),
            (self.tr("Environment"), self.environment),
            (self.tr("Docker image"), self.docker_image),
            (self.tr("Processes"), self.processes),
            (self.tr("Sweep points at once"), self.jobs),
        ):
            widget.setAccessibleName(label)
            form.addRow(label, widget)
        self.use_engine_file.toggled.connect(self._update_enabled)
        self._update_enabled()
        check_row = QHBoxLayout()
        check_row.addWidget(self.check_button)
        check_row.addWidget(self.check_result, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(check_row)
        layout.addWidget(buttons)

    def settings(self) -> EngineSettings:
        """Return the settings as shown."""
        return EngineSettings(
            use_engine_file=self.use_engine_file.isChecked(),
            mode=self.mode.currentText(),
            executable=self.executable.text().strip() or "omphys",
            wsl_distribution=self.wsl_distribution.text().strip(),
            micromamba=self.micromamba.text().strip(),
            environment=self.environment.text().strip() or "omphys",
            docker_image=self.docker_image.text().strip() or "omphys",
            processes=self.processes.value(),
            jobs=self.jobs.value(),
        )

    def check(self) -> None:
        """Check the engine as set in the dialog (in a thread)."""
        from omphys import __version__

        self.check_button.setEnabled(False)
        self.check_result.setText(self.tr("Checking..."))
        config = runner_config(self.settings(), self._engine)
        self._checker.start(config, self._working_dir, __version__)

    def _checked(self, result: EngineCheck) -> None:
        self.last_check = result
        self.check_button.setEnabled(True)
        sign = "✔" if result.ok else "✖"
        self.check_result.setText(f"{sign} {result.message}")
        self.check_result.setToolTip(" ".join(result.command))

    def _update_enabled(self) -> None:
        manual = not self.use_engine_file.isChecked()
        for widget in (
            self.mode,
            self.executable,
            self.wsl_distribution,
            self.micromamba,
            self.environment,
            self.docker_image,
        ):
            widget.setEnabled(manual)


def model_arguments(
    model_file: Path, sweep: bool, jobs: int = 1, output: str | None = None
) -> list[str]:
    """Return the ``omphys`` arguments of a run of ``model_file``, from its folder.

    ``jobs`` is how many points of a sweep are solved at once; ``output`` is the folder of the
    results, when it is not the engine's own choice.
    """
    from omphys_runner import progress_arguments

    arguments = progress_arguments("sweep" if sweep else "run", model_file.name, output)
    return [*arguments, "--jobs", str(jobs)] if sweep and jobs > 1 else arguments
