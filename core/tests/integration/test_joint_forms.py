"""Forms compiled as one module are those dolfinx compiles one by one, in fewer modules."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

FIELDS = 4


@pytest.fixture
def system() -> tuple[list[Any], list[Any]]:
    """A block system with cells of two regions, tagged facets, a zero block and equal blocks."""
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    square = mesh.create_unit_square(MPI.COMM_WORLD, 6, 6)
    space = fem.functionspace(square, ("Lagrange", 1))
    cells = np.arange(square.topology.index_map(2).size_local, dtype=np.int32)
    halves = mesh.meshtags(square, 2, cells, 1 + cells % 2)
    sides = mesh.locate_entities_boundary(square, 1, lambda x: np.isclose(x[0], 0.0))
    dx = ufl.Measure("dx", domain=square, subdomain_data=halves)
    ds = ufl.Measure(
        "ds", domain=square, subdomain_data=mesh.meshtags(square, 1, np.sort(sides), 3)
    )
    unknowns = [fem.Function(space) for _ in range(FIELDS)]
    for i, u in enumerate(unknowns):
        u.interpolate(lambda x, i=i: 1 + 0.3 * x[0] ** (i + 1) + 0.1 * x[1])
    v = ufl.TestFunction(space)
    rate = fem.Constant(square, 2.5)
    product = unknowns[0] * unknowns[1] ** 2
    rows = [
        ufl.inner(ufl.grad(u), ufl.grad(v)) * dx + rate * product * v * dx(1) + (u - 1) * v * ds(3)
        for u in unknowns
    ]
    return rows, unknowns


def test_same_matrix_and_residual_as_forms_compiled_one_by_one(
    system: tuple[list[Any], list[Any]],
) -> None:
    import numpy as np
    from dolfinx import fem

    from omphys.infrastructure.fenicsx.joint_forms import compile_residual

    rows, unknowns = system
    residual, jacobian = compile_residual(rows, unknowns, [])
    alone = fem.form(rows)
    blocks = fem.form(fem.forms.derivative_block(rows, unknowns))
    for i in range(FIELDS):
        found = fem.assemble_vector(residual[i]).array
        assert np.array_equal(found, fem.assemble_vector(alone[i]).array)
        assert np.abs(found).max() > 0
        for j in range(FIELDS):
            matrix = fem.assemble_matrix(jacobian[i][j])
            expected = fem.assemble_matrix(blocks[i][j])
            assert np.array_equal(matrix.to_dense(), expected.to_dense())
    assert not jacobian[0][3].integral_types  # u3 is not in the first equation
    assert jacobian[0][0].integral_types


def test_a_row_is_one_module_and_nothing_is_compiled_twice(
    system: tuple[list[Any], list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.infrastructure.fenicsx import joint_forms

    asked: list[int] = []
    compile_list = joint_forms._jit

    def counted(comm: Any, forms: list[Any]) -> Any:
        asked.append(len(forms))
        return compile_list(comm, forms)

    monkeypatch.setattr(joint_forms, "_LOADED", {})
    monkeypatch.setattr(joint_forms, "_jit", counted)
    rows, unknowns = system
    joint_forms.compile_residual(rows[2], unknowns[2], [])  # the member's own solver
    assert asked == [2]
    joint_forms.compile_residual(rows, unknowns, [])
    # A residual and the blocks of the fields it reads, u0 and u1 among them; the row of u2
    # lacks only the blocks of these two, and that of u3 is the same but for its field.
    assert asked == [2, 3, 3, 2]
    joint_forms.compile_residual(rows, unknowns, [])
    assert len(asked) == 4


def test_a_long_row_is_split(
    system: tuple[list[Any], list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import numpy as np
    from dolfinx import fem

    from omphys.infrastructure.fenicsx import joint_forms

    rows, unknowns = system
    _, whole = joint_forms.compile_residual(rows, unknowns, [])
    monkeypatch.setattr(joint_forms, "_LOADED", {})
    monkeypatch.setattr(joint_forms, "MAX_FORMS", 2)
    _, split = joint_forms.compile_residual(rows, unknowns, [])
    modules = {id(module) for _, module in joint_forms._LOADED.values()}
    assert len(modules) == 6  # of 2 + 1, 2 + 1 and 2 + 2 forms; the last row is as the third
    for a, b in zip(whole[3], split[3], strict=True):
        assert np.array_equal(fem.assemble_matrix(a).to_dense(), fem.assemble_matrix(b).to_dense())


def test_a_form_of_the_context_is_the_solvers_and_lists_go_to_dolfinx(
    system: tuple[list[Any], list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import numpy as np
    from dolfinx import fem

    from omphys.infrastructure.fenicsx import joint_forms

    rows, unknowns = system
    vector = fem.assemble_vector(fem.form(rows[0])).array
    joint_forms.compile_residual(rows[0], unknowns[0], [])
    given: list[Any] = []
    form = fem.form
    monkeypatch.setattr(
        fem, "form", lambda f, entity_maps=None: given.append(entity_maps) or form(f)
    )
    assert np.array_equal(fem.assemble_vector(joint_forms.compile_form(rows[0], [])).array, vector)
    assert given == []
    maps = [object()]
    compiled = joint_forms.compile_form([rows[0], None, rows[1]], maps)
    assert given == [maps]  # an entity map of a list of forms is not lost
    assert compiled[1] is None
    assert np.array_equal(fem.assemble_vector(compiled[0]).array, vector)


@pytest.mark.parametrize("blocked", [True, False], ids=["block", "single"])
@pytest.mark.parametrize("where", ["everywhere", 1, (1, 2)])
def test_a_jacobian_with_the_quadrature_of_its_residual(where: Any, blocked: bool) -> None:
    """With terms in 1/r and a load, only the matching degree makes it the derivative."""
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.joint_forms import compile_residual

    square = mesh.create_unit_square(MPI.COMM_SELF, 3, 3)
    space = fem.functionspace(square, ("Lagrange", 2))
    cells = np.arange(square.topology.index_map(2).size_local, dtype=np.int32)
    halves = mesh.meshtags(square, 2, cells, 1 + cells % 2)
    dx = ufl.Measure("dx", domain=square, subdomain_data=halves, subdomain_id=where)
    u, v, r = fem.Function(space), ufl.TestFunction(space), ufl.SpatialCoordinate(square)[0]
    residual = (u * v / (r + 0.01) - r**5 * v) * dx

    def product(match: bool) -> tuple[Any, Any]:
        """The matrix times ones, and the change of the residual it stands for."""
        if blocked:
            [row], [[block]] = compile_residual([residual], [u], [], match)
        else:
            row, block = compile_residual(residual, u, [], match)
        u.x.array[:] = 0
        before = fem.assemble_vector(row).array.copy()
        u.x.array[:] = 1
        change = fem.assemble_vector(row).array - before
        return fem.assemble_matrix(block).to_dense() @ u.x.array, change

    found, change = product(match=True)
    assert np.abs(found - change).max() < 1e-13 * np.abs(change).max()
    found, change = product(match=False)
    assert np.abs(found - change).max() > 1e-6 * np.abs(change).max()


def test_equal_degrees_and_given_ones_are_left_alone(
    system: tuple[list[Any], list[Any]],
) -> None:
    import ufl

    from omphys.infrastructure.fenicsx.joint_forms import with_degrees_of

    rows, unknowns = system
    [test] = rows[3].arguments()
    dx = ufl.Measure("dx", domain=unknowns[3].function_space.mesh)
    stiffness = ufl.inner(ufl.grad(unknowns[3]), ufl.grad(test)) * dx
    same = ufl.derivative(stiffness, unknowns[3])
    assert with_degrees_of(stiffness, same) is same
    fixed = ufl.derivative(unknowns[3] ** 2 * test * dx(degree=2), unknowns[3])
    assert with_degrees_of(unknowns[3] ** 2 * test * dx(degree=2), fixed) is fixed
