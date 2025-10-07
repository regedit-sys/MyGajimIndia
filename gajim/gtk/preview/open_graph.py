# This file is part of Gajim.
#
# SPDX-License-Identifier: GPL-3.0-only

from __future__ import annotations

from gi.repository import Gdk
from gi.repository import GLib
from gi.repository import Gtk

from gajim.common.i18n import _
from gajim.common.structs import OpenGraphData

from gajim.gtk.menus import get_preview_menu
from gajim.gtk.util.misc import get_ui_string
from gajim.gtk.widgets import GajimPopover


@Gtk.Template.from_string(string=get_ui_string("preview/open_graph.ui"))
class OpenGraphPreviewWidget(Gtk.Box):

    __gtype_name__ = "OpenGraphPreviewWidget"

    _image_button: Gtk.Button = Gtk.Template.Child()
    _title_label: Gtk.Label = Gtk.Template.Child()
    _description_label: Gtk.Label = Gtk.Template.Child()

    def __init__(self, uri: str, og_data: OpenGraphData) -> None:
        Gtk.Box.__init__(self)

        # TODO: use canonical URL instead?
        self._uri = uri
        if title := og_data.get("title"):
            self._title_label.set_text(title)
        if description := og_data.get("description"):
            self._description_label.set_text(description)
        else:
            self._description_label.set_visible(False)

        self._image_button.set_tooltip_text(_("Open %s") % self._uri)
        self._image_button.set_action_target_value(GLib.Variant("s", self._uri))

        self._menu_popover = GajimPopover(None)
        self.append(self._menu_popover)

        gesture_secondary_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        gesture_secondary_click.connect("pressed", self._on_preview_clicked)
        self.add_controller(gesture_secondary_click)

    def _on_preview_clicked(
        self,
        _gesture_click: Gtk.GestureClick,
        _n_press: int,
        x: float,
        y: float,
    ) -> None:
        assert self._uri is not None
        menu = get_preview_menu(self._uri)
        self._menu_popover.set_menu_model(menu)
        self._menu_popover.set_pointing_to_coord(x, y)
        self._menu_popover.popup()
