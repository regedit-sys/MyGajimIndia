import unittest
from unittest.mock import MagicMock

import cairo
from gi.repository import Gst

Gst.init([])

from test.common.jingle_bells.helper import AdhocAsyncTestCase
from test.common.jingle_bells.helper import create_test_session_pair
from test.common.jingle_bells.helper import mock_app_settings_get

from gajim.common import app
from gajim.common.jingle_bells import adhoc_async
from gajim.common.jingle_bells.adhoc_async import nap

import gajim.gtk.call_window

app.get_client = MagicMock()


def create_pfp_cairo_surface(text):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 200)
    context = cairo.Context(surface)
    context.set_font_size(20)
    text_extents = context.text_extents(text)

    x = (200 - text_extents.width) / 2
    y = (200 - text_extents.height) / 2

    context.move_to(x, y)
    context.show_text(text)
    return surface


def add_mock_window_handler(name, session, res_cb):
    def _cb(ev):
        res_cb(create_mock_window(name, session))

    session.stream.handlers["call-started"].append(_cb)
    return


def create_mock_window(name, session):
    # tie in event window callbacks with the mock session.stream
    with unittest.mock.patch(
        "gajim.gtk.call_window.EventHelper.register_events"
    ) as register_events:
        register_events.side_effect = lambda list_: [
            session.stream.handlers[name].append(func)
            for name, prio, func in list_
        ]
        win = gajim.gtk.call_window.CallWindow(MagicMock(), session)

    win.move({"romeo": -700, "juliet": 700}[name], 0)
    win.show()
    return win


@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class SingleWindowTest(AdhocAsyncTestCase):
    def setUp(self):
        self._client_patcher = unittest.mock.patch(
            "gajim.gtk.call_window.app.get_client",
        )
        self.mock = self._client_patcher.start()
        self.mock().get_module().get_contact().get_avatar.side_effect = (
            lambda *args, **kwargs: create_pfp_cairo_surface(
                str(self.mock().get_module().get_contact.call_args[0][0])
            )
        )

    async def test_end_call_click_calls_terminate(self, _):
        """Clicking the end cal button terminates the call"""
        session = MagicMock()
        window = create_mock_window("juliet", session)
        window._ui._builder.get_object("end_call_button").emit("clicked")
        session.terminate.assert_called()

@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class WindowTest(AdhocAsyncTestCase):
    def setUp(self):
        self._client_patcher = unittest.mock.patch(
            "gajim.gtk.call_window.app.get_client",
        )
        self.mock = self._client_patcher.start()
        self.mock().get_module().get_contact().get_avatar.side_effect = (
            lambda *args, **kwargs: create_pfp_cairo_surface(
                str(self.mock().get_module().get_contact.call_args[0][0])
            )
        )

        self.romeo_session, self.juliet_session = create_test_session_pair()
        self.romeo_win_f = adhoc_async.MyFuture()
        self.juliet_win_f = adhoc_async.MyFuture()
        add_mock_window_handler(
            "romeo", self.romeo_session, self.romeo_win_f.set_result
        )
        add_mock_window_handler(
            "juliet", self.juliet_session, self.juliet_win_f.set_result
        )

        self.juliet_session.start_incoming()

    async def tearDown(self):
        self.romeo_session.terminate()
        await nap(500)

    async def test_video(self, *args):
        """Setting up two windows and sending video between them"""
        self.romeo_session.start_outgoing("user@host.im", ("audio", "video"))
        self.juliet_session.accept()
        romeo_window = await self.romeo_win_f
        juliet_window = await self.juliet_win_f
        romeo_window.set_title("Romeo's Window")
        juliet_window.set_title("Juliet's Window")
        await nap(5000)

    async def test_audio(self, *args):
        """Setting up two windows and sending audio between them"""
        self.romeo_session.start_outgoing("user@host.im")
        await nap(100)
        self.juliet_session.accept()
        romeo_window = await self.romeo_win_f
        await nap(100)
        juliet_window = await self.juliet_win_f
        await nap(2000)  # sound


@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class VideoWindowTest(AdhocAsyncTestCase):
    def setUp(self):
        self._client_patcher = unittest.mock.patch(
            "gajim.gtk.call_window.app.get_client"
        )
        self.mock = self._client_patcher.start()
        self.mock().get_module().get_contact().get_avatar.side_effect = (
            lambda *args, **kwargs: create_pfp_cairo_surface(
                str(self.mock().get_module().get_contact.call_args[0][0])
            )
        )
        self.incoming_pipe = Gst.parse_launch(
            f'videotestsrc ! textoverlay text="incoming video" font-desc=100 ! videoconvert '
            '! glsinkbin sync=false sink="gtkglsink name=gtkglsink0" name=glsinkbin0'
        )
        self.self_pipe = Gst.parse_launch(
            f'videotestsrc pattern=snow ! textoverlay text="self video" font-desc=100 ! videoconvert '
            '! glsinkbin sync=false sink="gtkglsink name=gtkglsink0" name=glsinkbin0'
        )

        self.incoming_widget = (
            self.incoming_pipe.get_by_name("glsinkbin0")
            .get_property("sink")
            .get_property("widget")
        )
        self.self_widget = (
            self.self_pipe.get_by_name("glsinkbin0")
            .get_property("sink")
            .get_property("widget")
        )

    async def test(self, _):
        """Displaying video inside CallWindow"""
        win = gajim.gtk.call_window.CallWindow(
            account := MagicMock(), mock_session := MagicMock()
        )
        mock_session.get_self_widget.return_value = self.self_widget
        mock_session.start_self_video.side_effect = (
            lambda *args: self.self_pipe.set_state(Gst.State.PLAYING)
        )
        call_updated_event = MagicMock()
        call_updated_event.content.media = "video"
        call_updated_event.content.incoming.get_widget.return_value = (
            self.incoming_widget
        )
        await nap(500)
        win._on_call_updated(call_updated_event)
        self.incoming_pipe.set_state(Gst.State.PLAYING)
        await nap(1000)
        win.destroy()

    def tearDown(self):
        self.incoming_pipe.set_state(Gst.State.NULL)
        self.self_pipe.set_state(Gst.State.NULL)
