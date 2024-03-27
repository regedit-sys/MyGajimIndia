# This file is part of Gajim.
#
# SPDX-License-Identifier: GPL-3.0-only

from __future__ import annotations

import logging
from typing import Any

from gi.repository import GLib
from gi.repository import Gdk
from gi.repository import Gtk

from gajim.common import app
from gajim.common import ged
from gajim.common.const import AvatarSize
from gajim.common.const import CallType
from gajim.common.const import JingleState
from gajim.common.events import CallUpdated
from gajim.common.ged import EventHelper
from gajim.common.i18n import _
from gajim.common.jingle_bells.jingle_av_session import JingleAVSession
from gajim.gtk.builder import get_builder

log = logging.getLogger('gajim.gtk.call_window')


class CallWindow(Gtk.ApplicationWindow, EventHelper):
    def __init__(self, account: str, session: JingleAVSession) -> None:
        Gtk.ApplicationWindow.__init__(self)
        EventHelper.__init__(self)
        self.set_application(app.app)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_show_menubar(False)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_resizable(True)
        self.set_default_size(700, 600)
        self.set_name('CallWindow')
        self._session = session
        self._account = account
        self._client = app.get_client(account)
        contacts_module = self._client.get_module('Contacts')
        self._contact = contacts_module.get_contact(session.peer_jid.bare)
        self.set_title(_('Call with %s') % self._contact.name)
        
        self._video_widget_other = None
        self._video_widget_self = None

        self._ui = get_builder('call_window.ui')
        self.add(self._ui.av_box)
        
        self._ui.avatar_image.set_from_surface(
            self._contact.get_avatar(AvatarSize.CALL_BIG,
                                     self.get_scale_factor(),
                                     add_show=False))

        self.connect('destroy', self._on_destroy)
        self._ui.connect_signals(self)
        self.show_all()

        self.register_events([
            ('call-updated', ged.GUI2, self._on_call_updated),
            ('call-stopped', ged.GUI2, self._on_call_stopped),
            ('call-info', ged.GUI2, self._on_call_info),
        ])

    def _on_destroy(self, *args: Any) -> None:
        self._session.stop_self_video()
        self._session.terminate()
        self.unregister_events()
        self._ui.dtmf_popover.destroy()
        app.check_finalize(self)

    def _close_with_timeout(self, timeout: int = 3) -> None:
        self._ui.av_box.set_sensitive(False)
        GLib.timeout_add_seconds(timeout, self.destroy)

    def _on_upgrade_to_video_clicked(self, button: Gtk.Button) -> None:
        app.call_manager.upgrade_to_video_call()
        button.hide()

    def _on_call_stopped(self, ev):
        self._close_with_timeout(timeout=0)

    def _on_end_call_clicked(self, button: Gtk.Button) -> None:
        button.set_sensitive(False)
        self._session.terminate()
        self._close_with_timeout(timeout=1)

    def _on_enable_video_clicked(self, _button: Gtk.Button) -> None:
        app.call_manager.start_call(
            self._account, self._contact.jid, CallType.VIDEO)

    def _on_num_button_press(self,
                             button: Gtk.Button,
                             _event: Gdk.EventButton
                             ) -> None:
        button_id = Gtk.Buildable.get_name(button)
        key = button_id.split('_')[1]
        self._session.content_holder.find_content_by_media_type('audio').outgoing.dtmf_press(key)

    def _on_num_button_release(self,
                               _button: Gtk.Button,
                               _event: Gdk.EventButton
                               ) -> None:
        self._session.content_holder.find_content_by_media_type('audio').outgoing.dtmf_release()

    def _on_mic_volume_changed(self,
                               _button: Gtk.VolumeButton,
                               value: float
                               ) -> None:
        # self._session.mic_volume = value / 100
        pass


    def _on_output_volume_changed(self,
                                  _button: Gtk.VolumeButton,
                                  value: float
                                  ) -> None:
        pass

    def _on_call_updated(self, event: CallUpdated) -> None:
        if event.content.media == 'video':
            self._ui.avatar_image.hide()
            self._ui.video_box.show()
            if app.settings.get('video_see_self'):  # show self video
                w = self._session.get_self_widget()
                self._ui.outgoing_viewport.add(w)
                self._session.start_self_video()
                w.show()
            w = event.content.incoming.get_widget()
            self._ui.incoming_viewport.add(w)
            w.show()
            self._ui.outgoing_viewport.show()
        else:
            assert event.content.media == 'audio'
            self._ui.audio_buttons_box.set_sensitive(True)

    def _on_call_info(self, event):
        self._ui.jingle_connection_state.set_text(event.status)
