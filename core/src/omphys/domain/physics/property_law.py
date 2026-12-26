"""A law by name for a material property, published by a module (ADR 0068).

The model file names the law and gives its parameters::

    electrical_conductivity:
      model: electroporation_sigmoid
      initial: 0.1 S/m
      ...

and the core replaces it by the expression it stands for (ADR 0045) before any check, so
every reader of the property sees the same values and no formulation knows the law.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from omphys.domain.expressions import Expression
from omphys.domain.physics.parameters import Parameters, ParameterSpec, check_parameters
from omphys.domain.shared import Identifier, InvariantViolationError


@dataclass(frozen=True, slots=True)
class LawInput:
    """What a law reads: an expression the user may replace.

    Parameters
    ----------
    name : Identifier
        The key in the model file, e.g. ``field``.
    default : str
        The expression read when the key is left out, e.g. ``"norm(grad(electric_potential))"``.
    description : str, optional
        One line for documentation.
    """

    name: Identifier
    default: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class PropertyLaw:
    """A named law that gives a material property as an expression (ADR 0068).

    Parameters
    ----------
    name : Identifier
        Name in the model file (``model: <name>``) and of the entry point.
    property : Identifier
        The material property it gives, e.g. ``electrical_conductivity``.
    parameters : tuple of ParameterSpec
        Its constants, with their units and bounds.
    inputs : tuple of LawInput
        The expressions it reads.
    expression : callable
        ``expression(values)`` returns the text of the expression. ``values`` has, by name,
        the text of every parameter given (a number with its unit, ``0.1[S/m]``) and of every
        input, in parentheses. Pure: the same values give the same text.
    description : str, optional
        One line for documentation.
    check : callable, optional
        ``check(parameters)`` raises a ``DomainError`` if the values do not go together.

    Raises
    ------
    InvariantViolationError
        If a name is used twice, among the parameters and inputs.
    """

    name: Identifier
    property: Identifier
    parameters: tuple[ParameterSpec, ...]
    inputs: tuple[LawInput, ...]
    expression: Callable[[Mapping[str, str]], str]
    description: str = ""
    check: Callable[[Parameters], None] | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        names = [p.name for p in self.parameters] + [i.name for i in self.inputs]
        if len(set(names)) != len(names):
            msg = f"law {self.name}: a parameter or input is declared more than once"
            raise InvariantViolationError(msg)

    def expand(
        self, name: Identifier, given: Parameters, inputs: Mapping[str, str] | None = None
    ) -> Expression:
        """Return the expression of the property ``name`` for some values.

        Parameters
        ----------
        name : Identifier
            The property the law is given for.
        given : Parameters
            The constants.
        inputs : mapping of str to str, optional
            Expressions that replace the defaults of :attr:`inputs`.

        Raises
        ------
        DomainError
            If the law is of another property, a value is missing, unknown or out of
            bounds, or an input is not an expression.
        """
        where = f"law {self.name}"
        if name != self.property:
            msg = f"{where} gives {self.property}, not {name}"
            raise InvariantViolationError(msg)
        check_parameters(given, self.parameters, context=where)
        if self.check is not None:
            self.check(given)
        read = {str(i.name): i.default for i in self.inputs} | dict(inputs or {})
        for text in read.values():
            Expression.parse(text)  # its own error, rather than one inside the law's text
        units = {p.name: p.unit for p in self.parameters}
        values = {key: f"({text})" for key, text in read.items()}
        for key in given:
            unit = units[key]
            number = repr(given.get(key).to(unit))
            values[str(key)] = f"{number}[{unit}]" if unit else f"({number})"
        return Expression.parse(self.expression(values))
