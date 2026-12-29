"""Numbers as the model file has them, read and shown, in every language of the system.

Qt's own follow the system: there "1,5" may be 15 (a comma between thousands, which it drops)
and "1.5" too, where the comma is the decimal sign. Here nothing goes between thousands, and the
decimal sign is the point, or a comma that becomes one when the box is left (``1,5``). Any other
text, such as ``1,500``, which may be two numbers, stays while it is typed and is never made a
number: when the box is left, the value before comes back and a tip says what to write.

What is only shown has the point too: beside a field with ``2.5``, a ``2,5`` would look like
another kind of number. A large count has spaces between its thousands (:func:`counted`), which
nobody can take for a decimal sign.
"""

from __future__ import annotations

from PySide6.QtCore import QLocale, QPoint
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox, QToolTip, QWidget

from omphys_gui.model.units import pointed

Validated = tuple[QValidator.State, str, int]
"""What Qt asks of a text: whether it is a number, the text and the place of the cursor."""


class NumberBox(QDoubleSpinBox):
    """A real number."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setLocale(QLocale.c())
        self.setKeyboardTracking(False)  # else "1,5" has already set 1 when the comma comes

    def validate(self, text: str, position: int) -> Validated:
        """Let a comma stay, as a text that is not a number yet."""
        if "," in text:
            return QValidator.State.Intermediate, text, position
        return super().validate(text, position)

    def fixup(self, text: str) -> str:
        """Make a decimal comma a point, or say what to write; the value before then comes back."""
        text = pointed(text)
        if "," in text:
            tell(self, self.tr("Use a point for decimals, as in 1.5."))
            return text
        return super().fixup(text)


class WholeBox(QSpinBox):
    """A whole number."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setLocale(QLocale.c())
        self.setKeyboardTracking(False)  # else "1,5" has already set 1 when the comma comes

    def validate(self, text: str, position: int) -> Validated:
        """Let a comma or a point stay, as a text that is not a number yet."""
        if "," in text or "." in text:
            return QValidator.State.Intermediate, text, position
        return super().validate(text, position)

    def fixup(self, text: str) -> str:
        """Say what to write; Qt then puts the value before back."""
        if "," in text or "." in text:
            tell(self, self.tr("Write a whole number, with nothing between thousands."))
            return text
        return super().fixup(text)


def counted(count: int) -> str:
    """Write how many there are of something: ``12 500``, and ``1250`` as it is.

    Examples
    --------
    >>> counted(1250), counted(1234567).split()
    ('1250', ['1', '234', '567'])
    """
    return f"{count:,}".replace(",", "\N{NO-BREAK SPACE}") if abs(count) >= 10_000 else str(count)


def tell(box: QWidget, text: str) -> None:
    """Show a tip under a box that is in sight."""
    if box.isVisible():
        QToolTip.showText(box.mapToGlobal(QPoint(0, box.height())), text, box)
