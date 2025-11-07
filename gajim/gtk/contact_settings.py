# This file is part of Gajim.
#
# SPDX-License-Identifier: GPL-3.0-only

from gi.repository import Gtk
from nbxmpp.protocol import JID

from gajim.common.i18n import _

from gajim.gtk.const import Setting
from gajim.gtk.const import SettingKind
from gajim.gtk.const import SettingType
from gajim.gtk.settings import SettingsBox
from gajim.gtk.util.misc import redraw_message_rows


class ContactSettings(SettingsBox):
    def __init__(self, account: str, jid: JID) -> None:
        SettingsBox.__init__(self, account, str(jid))
        self.set_selection_mode(Gtk.SelectionMode.NONE)

        chat_state = {
            "disabled": _("Disabled"),
            "composing_only": _("Composing Only"),
            "all": _("All Chat States"),
        }

        settings: list[Setting] = [
            Setting(
                SettingKind.DROPDOWN,
                _("Send Chat State"),
                SettingType.CONTACT,
                "send_chatstate",
                props={"data": chat_state},
            ),
            Setting(
                SettingKind.SWITCH,
                _("Send Read Markers"),
                SettingType.CONTACT,
                "send_marker",
                desc=_("Let others know if you read up to this point"),
            ),
            Setting(
                SettingKind.SWITCH,
                _("Enable link previews"),
                SettingType.CONTACT,
                "enable_link_preview",
                desc=_("Display link previews sent by this contact"),
                callback=redraw_message_rows,
            ),
        ]

        for setting in settings:
            self.add_setting(setting)
        self.update_states()
