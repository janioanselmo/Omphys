"""Read from the controls of the results what a view says, and set them to show one (ADR 0076).

:func:`captured` writes what the results view shows as an entry of the model's ``views``;
:func:`show` draws one again. Neither knows the model file: that is
:mod:`omphys_gui.model.views` and :mod:`omphys_gui.qt.saved_views`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from omphys_gui.model import views
from omphys_gui.model.language import later, tr
from omphys_gui.model.views import AXES, View, ViewGoneError
from omphys_gui.view3d.results import Display, Section

if TYPE_CHECKING:
    from omphys_gui.view3d.results_widget import ResultsView


def captured(shown: ResultsView) -> dict[str, Any] | None:
    """Return the view that shows what is on the screen; ``None`` when nothing is."""
    page = shown.pages.currentWidget()
    if shown.results is None:
        return None
    if page is shown.quantity_page:
        key = shown.quantity_page.chosen
        return {"type": views.TABLE, "table": key} if key else None
    if page is shown.probe_page:
        plotted = shown.probe_page.as_view()
        return views.tidy(plotted) if plotted is not None else None
    field, frame = shown.field, shown.frame
    if field is None or frame is None or shown.mesh is None:
        return None
    display = shown.display
    view: dict[str, Any] = {
        "type": views.PICTURE,
        **views.reference(shown.results, field),
        "component": None if display.component is None else AXES[display.component],
        **views.instant_of(field, shown.frame_box.currentIndex()),
        "same_colours": shown.fixed_box.isChecked() and not field.modes and len(field.frames) > 1,
        "pictures_per_second": shown.speed_box.value() if shown.plays(field) else None,
    }
    if page is shown.line_page:
        line = shown.line_page.as_view()
        return views.tidy({**view, "type": views.LINE, **line}) if line is not None else None
    cut = display.section
    if cut.plane:
        view["cut"] = {"type": cut.kind, "normal": AXES[cut.axis], "position": cut.fraction}
    view |= {"deformed": display.warp, "arrows": display.arrows}
    view |= {"streamlines": display.streamlines, "equal_values": display.equal_values or None}
    # A view has no place for the body of an axisymmetric section, and its camera fits no other.
    view["camera"] = shown.camera if cut.plane or cut.kind == "none" else None
    return views.tidy(view)


def show(shown: ResultsView, view: object) -> None:
    """Draw a view; where the results do not have what it shows, say so in its place."""
    if shown.results is None:
        return
    try:
        if not isinstance(view, Mapping):
            raise ViewGoneError(tr(UNREADABLE))
        _show(shown, view)
    except ViewGoneError as gone:
        shown.show_gone(str(gone))
    except (KeyError, TypeError, ValueError, IndexError):  # written by hand, and not right
        shown.show_gone(tr(UNREADABLE))


UNREADABLE = later("This view cannot be read: the list of problems says why.")


def _show(shown: ResultsView, view: View) -> None:
    assert shown.results is not None
    kind = view.get("type")
    if kind == views.TABLE:
        shown.quantity_page.choose(str(view.get("table")))
        shown.show_page(shown.quantity_page)
        return
    if kind == views.PROBES:
        shown.probe_page.choose(view)
        shown.show_page(shown.probe_page)
        return
    if kind not in (views.PICTURE, views.LINE):
        raise ViewGoneError(tr(UNREADABLE))
    place = views.find_field(view, shown.results)
    instant = views.find_frame(view, shown.results.fields[place])
    look = display_of(view) if kind == views.PICTURE else None
    if kind == views.LINE:
        shown.line_page.ask(view)
    shown.restore(
        place,
        instant,
        views.component_of(view),
        look,
        same_colours=bool(view.get("same_colours")),
        speed=int(view.get("pictures_per_second") or views.SPEED),
        camera=view.get("camera") if look is not None else None,
        page=shown.canvas if look is not None else shown.line_page,
    )


def display_of(view: View) -> Display:
    """Return how a picture is drawn."""
    cut = view.get("cut")
    section = Section()
    if cut is not None:
        kind = cut["type"]
        if kind not in ("clip", "slice"):
            raise ValueError(kind)
        section = Section(
            kind, AXES.index(cut.get("normal", "x")), float(cut.get("position", 0.5))
        )
    scale = view.get("deformed")
    return Display(
        section=section,
        warp=None if scale is None else float(scale),
        arrows=bool(view.get("arrows")),
        streamlines=bool(view.get("streamlines")),
        equal_values=int(view.get("equal_values") or 0),
    )
