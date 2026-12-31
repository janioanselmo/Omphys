"""Forms that are always used together, compiled as one module.

dolfinx compiles each form of a list on its own, and starting the C compiler costs far more than
the code of a small form: a monolithic group of *n* fields has up to *n*² Jacobian blocks, each a
start of the compiler. FFCx also accepts a list of forms and writes them in one module. Here a
residual and its Jacobian, or one row of a block system, are one module, looked up in dolfinx's own
cache with dolfinx's own options and, with MPI, compiled by the first process only.

One module for a row, not for the whole system: a change in one equation compiles that row again
and leaves the others in the cache.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys.infrastructure.fenicsx.clocks import settled

MAX_FORMS = 16
"""Most forms in one module: the rows of large systems are split.

Another run that needs a module being compiled waits for it 10 s at most (``timeout`` of the JIT
options). One of 29 forms took up to 10 s on a busy 4-core notebook (2026-12-26).
"""

_LOADED: dict[tuple[int, str], tuple[Any, Any]] = {}
"""Forms compiled here in this process: (compiled form, module) by :func:`_key`.

A member of a monolithic group has its own solver, so its residual and its diagonal block are asked
for again by the block system. Every process of a parallel run compiles the same forms in the same
order, so what is left to compile is the same on all of them.
"""


def compile_residual(
    residual: Any, u: Any, entity_maps: Sequence[Any], match_quadrature: bool = False
) -> tuple[Any, Any]:
    """Compile ``F(u; v) = 0`` and its Jacobian; return both as dolfinx forms.

    Parameters
    ----------
    residual : ufl.Form or list of ufl.Form
        The residual, or one per row of a block system.
    u : dolfinx.fem.Function or list of dolfinx.fem.Function
        The unknown, or one per row.
    entity_maps : sequence of dolfinx.mesh.EntityMap
        Those of the sub-meshes the forms read.
    match_quadrature : bool
        Integrate the Jacobian with the quadrature of the residual where its own estimate is
        lower (:func:`with_degrees_of`).

    Returns
    -------
    tuple
        The residual and the Jacobian, as ``dolfinx.fem.petsc.NonlinearProblem`` takes them: a
        form each, or a list and a list of lists.
    """
    import ufl
    from dolfinx.fem.forms import derivative_block

    residual = settled(residual)
    jacobian = derivative_block(residual, u)
    if not isinstance(residual, list):
        if match_quadrature:
            jacobian = with_degrees_of(residual, jacobian)
        return tuple(compile_together([residual, jacobian], entity_maps))
    rows = []
    for row, blocks in zip(residual, jacobian, strict=True):
        read = set(row.coefficients())
        if match_quadrature:
            blocks = [
                with_degrees_of(row, block) if field in read else block
                for field, block in zip(u, blocks, strict=True)
            ]
        rows.append(
            compile_together(
                [
                    row,
                    *(
                        block if field in read else ufl.ZeroBaseForm(block.arguments())
                        for field, block in zip(u, blocks, strict=True)
                    ),
                ],
                entity_maps,
            )
        )
    return [row[0] for row in rows], [row[1:] for row in rows]


def with_degrees_of(residual: Any, derivative: Any) -> Any:
    """Return ``derivative`` with the quadrature of ``residual`` where its own degree is lower.

    UFL estimates a degree for each form. What a residual reads that its derivative does not (a
    load that varies in space) raises only the first, and the two rules then differ in terms that
    are not polynomials, such as those in 1/r (ADR 0018, note of 2026-12-28). An integral with a
    degree of its own, those whose estimates agree and a derivative that divides by no position are
    left as they are: so is the compiled form.
    """
    import ufl

    if not derivative.integrals() or not _divides_by_position(derivative):
        return derivative
    wanted, own = _estimated_degrees(residual), _estimated_degrees(derivative)
    changed, integrals = False, []
    for integral in derivative.integrals():
        ids = integral.subdomain_id()
        places = [
            (integral.integral_type(), "otherwise" if i == "everywhere" else i)  # as UFL's data
            for i in (ids if isinstance(ids, tuple) else (ids,))
        ]
        here = [own[place] for place in places if place in own]  # none where it is zero
        degree = max((wanted.get(place, 0) for place in places), default=0)
        if here and degree > max(here) and "quadrature_degree" not in integral.metadata():
            metadata = {**integral.metadata(), "quadrature_degree": degree}
            integral = integral.reconstruct(metadata=metadata)
            changed = True
        integrals.append(integral)
    return ufl.Form(integrals) if changed else derivative


def _divides_by_position(form: Any) -> bool:
    """Whether a term of ``form`` has a quotient by, or a power < 0 of, the coordinates."""
    import ufl
    from ufl.corealg.traversal import unique_pre_traversal

    def reads_position(expression: Any) -> bool:
        return any(
            isinstance(e, ufl.classes.SpatialCoordinate) for e in unique_pre_traversal(expression)
        )

    for integral in ufl.algorithms.expand_derivatives(form).integrals():
        for e in unique_pre_traversal(integral.integrand()):
            if isinstance(e, ufl.classes.Division):
                divisor = e.ufl_operands[1]
            elif isinstance(e, ufl.classes.Power):
                divisor, exponent = e.ufl_operands
                if isinstance(exponent, ufl.classes.ScalarValue) and float(exponent) >= 0:
                    continue
            else:
                continue
            if reads_position(divisor):
                return True
    return False


def _estimated_degrees(form: Any) -> dict[tuple[str, Any], int]:
    """Return the degree that FFCx estimates at each (integral type, subdomain)."""
    import ufl

    data = ufl.algorithms.compute_form_data(
        ufl.algorithms.expand_derivatives(form),
        do_apply_function_pullbacks=True,
        do_apply_integral_scaling=True,
        do_apply_geometry_lowering=True,
        preserve_geometry_types=(ufl.classes.Jacobian,),
        do_apply_restrictions=True,
        do_append_everywhere_integrals=False,
    )
    degrees: dict[tuple[str, Any], int] = {}
    for part in data.integral_data:
        for integral in part.integrals:
            metadata = integral.metadata()
            if "quadrature_degree" in metadata:
                continue
            for place in part.subdomain_id:
                key = (part.integral_type, place)
                found = int(metadata["estimated_polynomial_degree"])
                degrees[key] = max(degrees.get(key, 0), found)
    return degrees


def compile_form(form: Any, entity_maps: Sequence[Any]) -> Any:
    """Return ``dolfinx.fem.form(form)``, without compiling it if a solver here already did.

    ``form`` is anything dolfinx takes: a form, or lists of them, ``None`` among them.
    """
    import ufl
    from dolfinx import fem

    form = settled(form)
    if isinstance(form, ufl.Form) and form.integrals() and _key(form) in _LOADED:
        return _bind(form, entity_maps)
    return fem.form(form, entity_maps=list(entity_maps) or None)


def compile_together(forms: Sequence[Any], entity_maps: Sequence[Any]) -> list[Any]:
    """Return the dolfinx forms of ``forms`` (zero ones too, after a first that is not).

    The new ones are compiled together.

    A form this process already compiled here is not compiled again, whatever module it is in.
    """
    import ufl

    new = {
        _key(form): form
        for form in forms
        if isinstance(form, ufl.Form) and _key(form) not in _LOADED
    }
    pending = list(new.values())
    for start in range(0, len(pending), MAX_FORMS):
        part = pending[start : start + MAX_FORMS]
        compiled, module = _jit(_mesh(part[0]).comm, part)
        for form, item in zip(part, compiled, strict=True):
            _LOADED[_key(form)] = (item, module)
    return [
        _bind(form, entity_maps)
        if isinstance(form, ufl.Form)
        else _zero(form, _mesh(forms[0]), entity_maps)
        for form in forms
    ]


def _zero(form: Any, mesh: Any, entity_maps: Sequence[Any]) -> Any:
    """Return the dolfinx form of a zero one, on the (C++) ``mesh`` of the others of its row.

    ``dolfinx.fem.form`` takes the mesh of the test function and no entity maps, so it refuses a
    block between two sub-meshes: that of two groups of a broken field that share no interface.
    """
    from dolfinx import default_scalar_type, fem

    return fem.Form(
        fem.form_cpp_class(default_scalar_type)(
            spaces=[a.ufl_function_space()._cpp_object for a in form.arguments()],
            integrals={},
            coefficients=[],
            constants=[],
            need_permutation_data=False,
            entity_maps=[entity_map._cpp_object for entity_map in entity_maps],
            mesh=mesh,
        )
    )


def _mesh(form: Any) -> Any:
    """Return the (C++) mesh a form is integrated on."""
    [domain] = form.subdomain_data()
    return domain.ufl_cargo()


def _key(form: Any) -> tuple[int, str]:
    """Return how many processes compile the form, and its signature.

    What one process compiled alone must not count as loaded when all of them compile together:
    the others would wait for it.
    """
    return _mesh(form).comm.size, form.signature()


def _jit(comm: Any, forms: list[Any]) -> tuple[Any, Any]:
    """Compile ``forms`` as one module, or load it from the cache: ``dolfinx.jit`` for a list."""
    import ffcx
    import ffcx.codegeneration.jit
    from dolfinx import default_scalar_type, jit

    @jit.mpi_jit_decorator  # type: ignore[untyped-decorator]
    def compile_list(forms: list[Any]) -> tuple[Any, Any]:
        options = ffcx.get_options({"scalar_type": default_scalar_type})
        compiled, module, _ = ffcx.codegeneration.jit.compile_forms(
            forms, options=options, **jit.get_options()
        )
        return compiled, module

    result: tuple[Any, Any] = compile_list(comm, forms)
    return result


def _bind(form: Any, entity_maps: Sequence[Any]) -> Any:
    """Return the dolfinx form of a compiled one, as ``dolfinx.fem.form`` builds it."""
    from dolfinx import default_scalar_type, fem
    from dolfinx.fem.forms import get_integration_domains

    compiled, module = _LOADED[_key(form)]
    [data] = form.subdomain_data().values()  # one integration mesh, as dolfinx assumes
    offsets, ids = compiled.form_integral_offsets, compiled.form_integral_ids
    subdomains = {}
    for position in range(len(fem.IntegralType)):
        kind = fem.IntegralType(position)
        if (tags := data.get(kind.name)) is None:
            continue
        assert all(t is tags[0] for t in tags if t is not None)
        wanted = [ids[i] for i in range(offsets[position], offsets[position + 1])]
        subdomains[kind] = get_integration_domains(kind, tags[0], wanted)
    fields = form.coefficients()
    positions = compiled.original_coefficient_positions
    bound = fem.form_cpp_class(default_scalar_type)(
        [module.ffi.cast("uintptr_t", module.ffi.addressof(compiled))],
        [argument.ufl_function_space()._cpp_object for argument in form.arguments()],
        [fields[positions[i]]._cpp_object for i in range(compiled.num_coefficients)],
        [constant._cpp_object for constant in form.constants()],
        subdomains,
        [entity_map._cpp_object for entity_map in entity_maps],
        _mesh(form),
    )
    return fem.Form(bound, compiled, None, module)
