r"""Quadrature degree of the volume terms, where UFL's own estimate is too low or too high.

UFL estimates the degree of an integrand by adding up its factors. It adds 2 for a
function that is not a polynomial (``exp``, a power that is not a whole number),
but nothing for a quotient: :math:`c / (K + c)` counts as :math:`c^2`. A stiff rate
of that form (Michaelis-Menten), balanced by a source, then leaves an error larger
than that of the discretisation, up to 3 times with P2. :func:`nonlinear_terms`
adds the same 2 for the terms divided by the unknown.

The SUPG terms have a rule of their own
(:mod:`~omphys.infrastructure.fenicsx.streamline`). A degree the model fixes
(``discretization.quadrature_degree``) stands. ufl is imported inside the functions.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx.context import (
    FenicsxContext,
    FenicsxFormulation,
    NonlinearTerms,
)

QUOTIENT_DEGREE = 2
"""Degrees added for a term divided by the unknown (what UFL adds for ``exp``)."""


def nonlinear_terms(
    formulation: FenicsxFormulation, context: FenicsxContext, setup: PhysicsSetup, u: Any
) -> NonlinearTerms | None:
    """Return the formulation's nonlinear terms, a quotient by the field sampled finely enough.

    With such a quotient, the volume terms without a fixed degree get the largest
    UFL estimate among them plus :data:`QUOTIENT_DEGREE`; otherwise the terms are
    as the formulation gives them.

    Parameters
    ----------
    formulation : FenicsxFormulation
        The physics' formulation.
    context : FenicsxContext
        The physics' context.
    setup : PhysicsSetup
        The physics' setup.
    u : Any
        The function the terms are built on.
    """
    from ufl.form import Form

    terms = formulation.nonlinear(context, setup, u)
    if terms is None:
        return None
    integrals = terms.form.integrals()
    free = [
        integral
        for integral in integrals
        if integral.integral_type() == "cell" and "quadrature_degree" not in integral.metadata()
    ]
    space = u.function_space
    if not any(quotient_margin(integral.integrand(), space) for integral in free):
        return terms
    degree = estimated_degree(Form(free), stand_ins(context)) + scaling_degree(context)
    raised = with_quadrature(Form(free), degree + QUOTIENT_DEGREE)
    kept = [integral for integral in integrals if not any(integral is f for f in free)]
    return dataclasses.replace(terms, form=raised + Form(kept) if kept else raised)


def quotient_margin(expression: Any, space: Any) -> int:
    """:data:`QUOTIENT_DEGREE` if the expression divides by a function of a space, else 0.

    A denominator with only the gradient of the function does not count.
    """
    from ufl.classes import Division

    pending, seen = [expression], set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, Division) and _reads_value(node.ufl_operands[1], space):
            return QUOTIENT_DEGREE
        pending.extend(node.ufl_operands)
    return 0


def _reads_value(expression: Any, space: Any) -> bool:
    """Whether an expression contains a function of the space outside a derivative."""
    from ufl.classes import Coefficient, Derivative

    if isinstance(expression, Coefficient):
        return bool(expression.ufl_function_space() == space)
    if isinstance(expression, Derivative):
        return False
    return any(_reads_value(operand, space) for operand in expression.ufl_operands)


def stand_ins(context: FenicsxContext) -> dict[Any, Any]:
    """Map the other physics' fields of too low a degree to coefficients of the model's.

    Those are the P1 placeholders of a coupled group; a function already solved
    has the degree of its own space and stays as it is.
    """
    import ufl
    from basix.ufl import element
    from ufl.algorithms import extract_coefficients

    degrees = {
        str(variable.name): setup.discretization.degree
        for setup in context.model.physics
        for variable in setup.interface.variables
    }
    stand_ins: dict[Any, Any] = {}
    for name, field in context.fields.items():
        degree = degrees.get(name, 0)
        for coefficient in extract_coefficients(field):
            space = coefficient.ufl_function_space()
            if space.ufl_element().embedded_superdegree >= degree:
                continue
            domain = space.ufl_domain()
            higher = element(
                "Lagrange", domain.ufl_cell().cellname, degree, shape=coefficient.ufl_shape
            )
            stand_ins[coefficient] = ufl.Coefficient(ufl.FunctionSpace(domain, higher))
    return stand_ins


def estimated_degree(expression: Any, stand_ins: Mapping[Any, Any]) -> int:
    """UFL's estimate of the polynomial degree of an expression, or of a form's integrands."""
    import ufl
    from ufl.algorithms import expand_derivatives
    from ufl.algorithms.estimate_degrees import estimate_total_polynomial_degree
    from ufl.form import Form

    if stand_ins:
        expression = ufl.replace(expression, dict(stand_ins))
    expanded = expand_derivatives(expression)
    if isinstance(expanded, Form) and not expanded.integrals():
        return 0  # a term that vanishes, e.g. a source of zero
    return int(estimate_total_polynomial_degree(expanded))


def scaling_degree(context: FenicsxContext) -> int:
    """Degree of the Jacobian determinant of the cells (0: straight simplices).

    UFL adds it to its own estimates, not to a degree given in the measure.
    """
    import ufl
    from ufl.algorithms.apply_geometry_lowering import apply_geometry_lowering

    determinant = ufl.JacobianDeterminant(context.mesh.ufl_domain())
    return estimated_degree(apply_geometry_lowering(determinant), {})


def with_quadrature(form: Any, degree: int) -> Any:
    """Return the form with a fixed quadrature degree on each of its integrals."""
    from ufl.form import Form

    return Form(
        [
            integral.reconstruct(metadata={**integral.metadata(), "quadrature_degree": degree})
            for integral in form.integrals()
        ]
    )
