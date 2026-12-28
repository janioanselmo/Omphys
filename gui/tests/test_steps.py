"""The steps of making a model: where each section is, and how far each step is."""

from __future__ import annotations

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.outline import SECTION_KEYS, outline
from omphys_gui.model.steps import SECTIONS, Progress, Step, first_node, states, step_of
from omphys_gui.model.validation import Finding, Severity


def test_every_section_of_the_tree_is_in_one_step() -> None:
    placed = [section for sections in SECTIONS.values() for section in sections]
    assert sorted(placed) == sorted(SECTION_KEYS)
    assert step_of(("physics", "heat", "sources", 0)) is Step.PHYSICS


def test_a_step_is_ready_only_after_the_check_and_if_the_user_filled_it_in() -> None:
    model = {"materials": {"steel": {}}, "mesh": {}, "studies": {"steady": {}}}
    before = dict(states(model, (), checked=False))
    results = before.pop(Step.RESULTS)
    assert {state.progress for state in before.values()} == {Progress.CHECKING}
    assert results.progress is Progress.NOT_RUN
    after = states(model, (), checked=True)
    assert after[Step.MATERIALS].progress is Progress.READY
    assert after[Step.MESH].progress is Progress.DEFAULT


def test_only_a_run_makes_the_results_done() -> None:
    model = {"probes": {"p": {}}}
    assert states(model, (), checked=True)[Step.RESULTS].progress is Progress.NOT_RUN
    found = states(model, (), checked=True, results=True)
    assert found[Step.RESULTS].progress is Progress.SHOWN


def test_what_a_new_model_brings_is_not_ready() -> None:
    new = states(ModelDocument().data, (), checked=True)
    assert Progress.READY not in {state.progress for state in new.values()}


def test_a_step_counts_what_is_missing_or_wrong_also_while_checking() -> None:
    findings = [
        Finding(Severity.ERROR, "bad", ("physics", "heat", "type")),
        Finding(Severity.MISSING, "none", ("couplings", "joule")),
        Finding(Severity.WARNING, "odd", ("physics",)),
        Finding(Severity.NOTE, "so", ("mesh",)),
    ]
    found = states({"physics": {"heat": {}}, "mesh": {"size": 1}}, findings, checked=False)
    assert (found[Step.PHYSICS].progress, found[Step.PHYSICS].to_do) == (Progress.TO_DO, 2)
    assert found[Step.MESH].to_do == 0


def test_a_broken_text_has_states_too() -> None:
    assert states(None, (), checked=True)[Step.PHYSICS].progress is Progress.DEFAULT


def test_the_first_node_of_a_step_is_an_entry_of_its_main_section() -> None:
    nodes = outline({"physics": {"heat": {"type": "heat"}}, "probes": {"p": {}}})
    paths = {step: node and node.path for step in Step if (node := first_node(nodes, step)) or 1}
    assert paths == {
        Step.GEOMETRY: ("geometry",),
        Step.MATERIALS: ("materials",),
        Step.PHYSICS: ("physics", "heat"),
        Step.MESH: ("mesh",),
        Step.STUDY: ("studies",),
        Step.RESULTS: ("probes", "p"),
    }
    assert first_node(outline({}), Step.RESULTS) is None
