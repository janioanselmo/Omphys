"""The FEM manipulator puts the Omphys commands in place without asking the active workbench."""

from pathlib import Path

from omphys_freecad import commands, solver


def test_menu_entries_are_anchored_on_a_fem_only_command() -> None:
    entries = commands.FemManipulator().modifyMenuBar()

    assert entries == [
        {"insert": commands.COMMAND_NAME, "menuItem": "FEM_SolverZ88", "after": ""},
        {"insert": commands.CHECK_COMMAND_NAME, "menuItem": commands.COMMAND_NAME, "after": ""},
    ]


def test_toolbar_entry_is_anchored_on_a_fem_only_command() -> None:
    entries = commands.FemManipulator().modifyToolBars()

    assert entries == [{"insert": commands.COMMAND_NAME, "toolItem": "FEM_SolverControl"}]


def test_the_solver_and_its_command_show_the_omphys_icon() -> None:
    icon = commands.AddSolverCommand().GetResources()["Pixmap"]
    assert Path(icon).is_file()
    assert solver.ViewProxy.getIcon(None) == icon  # type: ignore[arg-type]
