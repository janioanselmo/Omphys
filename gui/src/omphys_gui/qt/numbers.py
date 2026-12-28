"""Number boxes that read a number as the model file does, in every language of the system.

Qt's own follow the system: there "1,5" may be 15 (a comma between thousands, which it drops)
and "1.5" too, where the comma is the decimal sign. Here the point is the decimal sign and
nothing goes between thousands. Any other text stays while it is typed, and is never made a
number: when the box is left, the value before comes back and a tip says what to write.
"""

from __future__ import annotations

from PySide6.QtCore import QLocale, QPoint
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox, QToolTip, QWidget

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
        """Say what to write; Qt then puts the value before back."""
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


def tell(box: QWidget, text: str) -> None:
    """Show a tip under a box that is in sight."""
    if box.isVisible():
        QToolTip.showText(box.mapToGlobal(QPoint(0, box.height())), text, box)
