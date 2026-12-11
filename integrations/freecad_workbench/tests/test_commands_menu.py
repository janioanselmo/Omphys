"""The FEM manipulator puts the Omphys commands in place without asking the active workbench."""

from omphys_freecad import commands


def test_menu_entries_are_anchored_on_a_fem_only_command() -> None:
    entries = commands.FemManipulator().modifyMenuBar()

    assert entries == [
        {"insert": commands.COMMAND_NAME, "menuItem": "FEM_SolverZ88", "after": ""},
        {"insert": commands.CHECK_COMMAND_NAME, "menuItem": commands.COMMAND_NAME, "after": ""},
    ]


def test_toolbar_entry_is_anchored_on_a_fem_only_command() -> None:
    entries = commands.FemManipulator().modifyToolBars()

    assert entries == [{"insert": commands.COMMAND_NAME, "toolItem": "FEM_SolverControl"}]
