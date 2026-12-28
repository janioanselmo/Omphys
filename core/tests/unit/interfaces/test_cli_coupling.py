"""Lines that ``omphys run`` prints about coupled solves (ADR 0018)."""

from omphys.interfaces.cli.main import _coupling_lines


def test_coupled_group_lines() -> None:
    entry = {
        "study": "main",
        "step": 1,
        "groups": [["electric", "heat"]],
        "strategy": "segregated",
        "tolerance": 1e-8,
        "max_iterations": 30,
        "relaxation": 1.0,
        "solves": 1,
        "iterations": 10,
        "max_iterations_per_solve": 10,
        "residuals": {"electric": 2.1e-14, "heat": 1.4e-15},
        "quantities": [
            {
                "coupling": "joule",
                "name": "joule_power",
                "region": "bar",
                "unit": "W",
                "value": 2.5,
            },
            {
                "coupling": "joule",
                "name": "joule_power",
                "region": None,
                "unit": "W",
                "value": 2.5,
            },
            {
                "coupling": "microwave",
                "name": "electromagnetic_wall_power",
                "boundary": "shell",
                "unit": "W",
                "value": 0.5,
            },
            {
                "coupling": "microwave",
                "name": "electromagnetic_wall_power",
                "boundary": None,
                "unit": "W",
                "value": 0.5,
            },
        ],
    }
    lines = _coupling_lines([entry])
    assert lines[0] == (
        "coupling (main, step 1): electric + heat; segregated (tolerance 1e-08, at most 30 "
        "iterations, relaxation 1): 10 iteration(s) in 1 solve(s), at most 10 per solve; last "
        "residuals electric 2.1e-14, heat 1.4e-15"
    )
    assert lines[1:] == [
        "joule.joule_power (region bar): 2.5 W",
        "joule.joule_power (total): 2.5 W",
        "microwave.electromagnetic_wall_power (boundary shell): 0.5 W",
        "microwave.electromagnetic_wall_power (total): 0.5 W",
    ]


def test_one_way_chain_has_no_iterations() -> None:
    entry = {
        "study": "main",
        "step": 2,
        "groups": [["electric"], ["heat"]],
        "strategy": "segregated",
        "tolerance": 1e-6,
        "max_iterations": 30,
        "relaxation": 1.0,
        "solves": 1,
        "iterations": 0,
        "max_iterations_per_solve": 0,
    }
    assert _coupling_lines([entry]) == [
        "coupling (main, step 2): electric, then heat; segregated (tolerance 1e-06, at most 30 "
        "iterations, relaxation 1)"
    ]


def test_monolithic_group_has_no_relaxation() -> None:
    entry = {
        "study": "main",
        "step": 1,
        "groups": [["electric", "heat"]],
        "strategy": "monolithic",
        "tolerance": 1e-8,
        "max_iterations": 50,
        "solves": 1,
        "iterations": 4,
        "max_iterations_per_solve": 4,
        "residuals": {"electric": 3e-15, "heat": 2e-16},
    }
    assert _coupling_lines([entry]) == [
        "coupling (main, step 1): electric + heat; monolithic (tolerance 1e-08, at most 50 "
        "iterations): 4 iteration(s) in 1 solve(s), at most 4 per solve; last residuals "
        "electric 3e-15, heat 2e-16"
    ]


def test_an_accelerated_loop_names_its_acceleration() -> None:
    entry = {
        "study": "main",
        "step": 1,
        "groups": [["electric", "heat"]],
        "strategy": "segregated",
        "tolerance": 1e-11,
        "max_iterations": 200,
        "relaxation": 1.0,
        "acceleration": "anderson",
        "history": 5,
        "solves": 1,
        "iterations": 25,
        "max_iterations_per_solve": 25,
        "residuals": {"electric": 3e-12, "heat": 2e-16},
    }
    assert _coupling_lines([entry]) == [
        "coupling (main, step 1): electric + heat; segregated (tolerance 1e-11, at most 200 "
        "iterations, relaxation 1, anderson acceleration): 25 iteration(s) in 1 solve(s), at "
        "most 25 per solve; last residuals electric 3e-12, heat 2e-16"
    ]


def test_a_monolithic_group_with_an_iterative_solver_reports_its_linear_iterations() -> None:
    linear = {
        "type": "fieldsplit",
        "krylov": "fgmres",
        "fieldsplit_type": "multiplicative",
        "blocks": {"electric": "hypre", "heat": "hypre"},
        "newton_iterations": 3,
        "linear_iterations": 24,
        "linear_iterations_per_newton": 8.0,
    }
    entry = {
        "study": "main",
        "step": 1,
        "groups": [["electric", "heat"]],
        "strategy": "monolithic",
        "tolerance": 1e-10,
        "max_iterations": 25,
        "linear_solver": linear,
        "solves": 1,
        "iterations": 3,
        "max_iterations_per_solve": 3,
        "residuals": {"electric": 3e-15, "heat": 2e-16},
    }
    assert _coupling_lines([entry]) == [
        "coupling (main, step 1): electric + heat; monolithic (tolerance 1e-10, at most 25 "
        "iterations): 3 iteration(s) in 1 solve(s), at most 3 per solve; last residuals "
        "electric 3e-15, heat 2e-16; linear solver fieldsplit multiplicative: 24 "
        "iteration(s), 8 per Newton iteration"
    ]
    entry["linear_solver"] = {"type": "direct", "newton_iterations": 3, "linear_iterations": 3}
    assert "linear solver" not in _coupling_lines([entry])[0]
