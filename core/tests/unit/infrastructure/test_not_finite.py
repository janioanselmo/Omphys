"""The words for a value that is not finite, and which PETSc errors count as a failed solve."""

from __future__ import annotations

import pytest

from omphys.infrastructure.fenicsx.not_finite import library_failure, said_of


class _PetscError(RuntimeError):
    def __init__(self, ierr: int) -> None:
        super().__init__(f"error code {ierr}")
        self.ierr = ierr


def test_an_error_of_mumps_or_lapack() -> None:
    assert library_failure(_PetscError(76))
    assert not library_failure(_PetscError(56))
    assert not library_failure(ValueError("76"))
    assert not library_failure(None)


def test_an_error_of_mumps_that_a_callback_raised() -> None:
    with pytest.raises(_PetscError) as caught:
        try:
            raise _PetscError(76)
        except _PetscError as error:
            raise _PetscError(101) from error
    assert library_failure(caught.value)


@pytest.mark.parametrize(
    ("names", "text"),
    [
        (["velocity"], "the equation of velocity"),
        (["velocity", "pressure"], "the equations of velocity and pressure"),
        (["a", "b", "c"], "the equations of a, b and c"),
    ],
)
def test_the_equations_are_named(names: list[str], text: str) -> None:
    assert said_of(names) == text
