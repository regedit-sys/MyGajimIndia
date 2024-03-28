import os
import unittest.mock
from test.common.jingle_bells.helper import AdhocAsyncTestCase
from test.common.jingle_bells.helper import mock_app_settings_get

import gi
import libdatachannel

from gajim.common.jingle_bells import adhoc_async
from gajim.common.jingle_bells import xmpp_sdp

gi.require_version("Gst", "1.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gst
from gi.repository import Gtk

from gajim.common.jingle_bells.codec_util import get_decode_bin_description
from gajim.common.jingle_bells.codec_util import get_encode_bin_description
from gajim.common.jingle_bells.content_holder import Content
from gajim.common.jingle_bells.content_holder import ContentHolder
from gajim.common.jingle_bells.content_holder import IncomingContentPiece
from gajim.common.jingle_bells.content_holder import OutgoingContentPiece

Gst.init([])


class MyWindowSingle(Gtk.Window):
    def __init__(self, widget):
        super().__init__(title="Hello World")
        self.add(widget)
        self.set_default_size(700, 700)
        self.show_all()


@unittest.skipUnless(os.environ.get('TEST_SOUNDS',False), 'TEST_SOUNDS not set')
@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class IncomingContentPieceTest(AdhocAsyncTestCase):
    async def _test_audio(self, track_desc):
        pc1, pc2, tr1, tr2 = await async_new_local_rtc_pc_test_pair(
            track_desc
        )
        outgoing_piece = OutgoingContentPiece("audio")
        incoming_piece = IncomingContentPiece("audio")
        async with adhoc_async.TimeoutContextManager(1500):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(outgoing_piece.play(tr1))
                n.start_soon(incoming_piece.play(tr2))
    def _get_track_desc(self, codec_id, codec_name_freq):
        return "\n".join(
                [
                    f"audio 9 UDP/TLS/RTP/SAVPF {codec_id}",
                    "c=IN IP4 0.0.0.0",
                    f"a=rtpmap:{codec_id} {codec_name_freq}",
                    "a=mid:audio",
                    "a=sendrecv",
                ]
            )

    async def test_audio_pcmu(self, *args):
        await self._test_audio(self._get_track_desc('0','PCMU/8000'))

    async def test_audio_pcma(self, *args):
        await self._test_audio(self._get_track_desc('8','PCMA/8000'))

    async def test_audio_g722(self, *args):
        await self._test_audio(self._get_track_desc('9','G722/8000'))

    async def test_audio_opus(self, *args):
        await self._test_audio(self._get_track_desc('111','opus/48000/2'))

    
    async def test_video(self, *args):
        pc1, pc2, tr1, tr2 = await async_new_local_rtc_pc_test_pair(
            sample_video_track_desc
        )
        outgoing_piece = OutgoingContentPiece.for_media("video")()
        incoming_piece = IncomingContentPiece("video")
        async with adhoc_async.TimeoutContextManager(1500):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(outgoing_piece.play(tr1))
                n.start_soon(incoming_piece.play(tr2))

@unittest.skipUnless(os.environ.get('TEST_SOUNDS',False), 'TEST_SOUNDS not set')
@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class OutgoingContentPieceTest(AdhocAsyncTestCase):
    def mock_track(self, media):
        track = unittest.mock.MagicMock()
        track.track_description = globals()[f"sample_{media}_track_desc"]
        return track

    async def test_self_video_only(self, *args):
        """Display our own video only"""
        piece = OutgoingContentPiece.for_media("video")()
        w = MyWindowSingle(piece.get_self_widget())
        async with adhoc_async.TimeoutContextManager(1000):
            await piece.play_self_video()
        w.destroy()

    async def test_send_video_self_video_enabled(self, *args):
        """Check video is being sent to peer, when self_video is enabled"""
        track = self.mock_track("video")
        piece = OutgoingContentPiece.for_media("video")()
        async with adhoc_async.TimeoutContextManager(1000):
            await piece.play(track)
        track.send_message.assert_called()

    async def test_send_audio(self, *args):
        """Check audio is being sent to peer"""
        track = self.mock_track("audio")
        piece = OutgoingContentPiece(
            "audio",
        )
        async with adhoc_async.TimeoutContextManager(2000):
            await piece.play(track)
        track.send_message.assert_called()

    async def test_self_and_send_at_once(self, *args):
        """Display our own video and send video to peer"""
        track = self.mock_track("video")
        piece = OutgoingContentPiece.for_media("video")()
        w = MyWindowSingle(piece.get_self_widget())
        async with adhoc_async.TimeoutContextManager(1500):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(piece.play(track))
                n.start_soon(piece.play_self_video())

        track.send_message.assert_called()
        w.destroy()

    async def test_self_and_send_delay(self, *args):
        """Display our own video, then a bit later start sending it to peer"""
        track = self.mock_track("video")
        piece = OutgoingContentPiece.for_media("video")()
        w = MyWindowSingle(piece.get_self_widget())
        async with adhoc_async.TimeoutContextManager(3000):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(piece.play_self_video())
                await adhoc_async.nap(1000)
                # Make sure we don't start sending until we want to
                track.send_message.assert_not_called()
                n.start_soon(piece.play(track))

        track.send_message.assert_called()
        w.destroy()

@unittest.skipUnless(os.environ.get('TEST_SOUNDS',False), 'TEST_SOUNDS not set')
@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class ContentTest(AdhocAsyncTestCase):
    async def test_self_video_separate_windows(self, _):
        c1 = Content("video")
        c2 = Content("video")
        c1_desc = await c1.set_local_description()
        c2_desc = await c2.set_remote_description(c1_desc)
        c1.set_remote_description_answer(c2_desc)
        await c1.track_open
        await c2.track_open
        await adhoc_async.nap(100)
        async with adhoc_async.TimeoutContextManager(3000):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(c1.outgoing.play_self_video())
                n.start_soon(c1.play())
                n.start_soon(c2.play())

    async def test_three_videos_gtk(self, _):
        """Display self video, the video we send and the video we get"""

        c1 = Content("video")
        c2 = Content("video")

        c1_desc = await c1.set_local_description()
        c2_desc = await c2.set_remote_description(c1_desc)
        c1.set_remote_description_answer(c2_desc)
        w = Gtk.Window()
        w.set_default_size(400, 200)
        w.add(grid := Gtk.Grid())
        grid.props.column_spacing = 10
        grid.add(label1 := Gtk.Label(label="Content1 self video"))
        grid.attach_next_to(
            c1.outgoing.get_self_widget(), label1, Gtk.PositionType.BOTTOM, 1, 1
        )
        grid.attach_next_to(
            label2 := Gtk.Label(label="Content1 incoming"),
            label1,
            Gtk.PositionType.RIGHT,
            1,
            1,
        )
        grid.attach_next_to(
            c1.incoming.get_widget(), label2, Gtk.PositionType.BOTTOM, 1, 1
        )

        grid.attach_next_to(
            label3 := Gtk.Label(label="Content2 incoming"),
            label2,
            Gtk.PositionType.RIGHT,
            1,
            1,
        )
        grid.attach_next_to(
            c2.incoming.get_widget(), label3, Gtk.PositionType.BOTTOM, 1, 1
        )

        w.show_all()

        async with adhoc_async.TimeoutContextManager(5000):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(c1.play())
                n.start_soon(c1.outgoing.play_self_video())
                n.start_soon(c2.play())
        w.destroy()

    async def test_audio(self, _):
        c1 = Content("audio")
        c2 = Content("audio")
        c1_desc = await c1.set_local_description()
        c2_desc = await c2.set_remote_description(c1_desc)
        c1.set_remote_description_answer(c2_desc)
        await c1.track_open
        await c2.track_open
        async with adhoc_async.TimeoutContextManager(2000):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(c1.play())
                n.start_soon(c2.play())
        await adhoc_async.nap(100)

@unittest.skipUnless(os.environ.get('TEST_SOUNDS',False), 'TEST_SOUNDS not set')
@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class ContentHolderTest(AdhocAsyncTestCase):
    async def test_audio(self, _):
        media_types = ["audio"]
        ch1 = ContentHolder()
        ch2 = ContentHolder()
        initiative = await ch1.initiate(media_types)
        self.assertSequenceEqual(sorted(ch1.contents.keys()), media_types)
        ch1.on_session_accept(await ch2.accept(initiative))
        async with adhoc_async.TimeoutContextManager(3500):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(ch1.play())
                n.start_soon(ch2.play())

    async def test_audio_video(self, _):
        media_types = ["audio", 'video']
        ch1 = ContentHolder()
        ch2 = ContentHolder()
        initiative = await ch1.initiate(media_types)
        self.assertSequenceEqual(sorted(ch1.contents.keys()), media_types)
        ch1.on_session_accept(await ch2.accept(initiative))
        async with adhoc_async.TimeoutContextManager(3500):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(ch1.play())
                n.start_soon(ch2.play())

    async def test_our_video_only(self, *args):
        media_types = ["audio", 'video']
        ch1 = ContentHolder()
        # ch1.precreate(media_types)
        # ch1.get_video_widget()




def new_local_rtc_pc_test_pair(track_description, cb):
    """
    Creates two interconnected PeerConnections with one track
    and calls cb(pc1,pc2,tr1,tr2)
    where pc1,tr1 is the initiator and pc2,tr2 is the acceptor.
    What's sent to tr1 goes to tr2 and vice versa.
    """

    def on_track_open(tr, name):
        open_tracks[name] = tr
        if len(open_tracks) == 2:
            cb(pc1, pc2, open_tracks["tr1"], open_tracks["tr2"])

    pc1 = libdatachannel.PeerConnection()
    pc2 = libdatachannel.PeerConnection()
    open_tracks = {}

    pc2.track_callback = lambda tr2: setattr(
        tr2, "open_callback", lambda: on_track_open(tr2, "tr2")
    )
    tr1 = pc1.add_track(track_description)
    tr1.open_callback = lambda: on_track_open(tr1, "tr1")

    pc1.local_description_callback = lambda x, y: pc2.set_remote_description(
        pc1.local_description, "offer"
    )
    pc2.local_description_callback = lambda x, y: pc1.set_remote_description(
        pc2.local_description, "answer"
    )
    pc1.set_local_description()


async def async_new_local_rtc_pc_test_pair(track_description):
    f = adhoc_async.MyFuture()
    new_local_rtc_pc_test_pair(
        track_description, lambda *args: f.set_result(args)
    )
    return await f


sample_audio_track_desc = "\n".join(
    [
        "audio 9 UDP/TLS/RTP/SAVPF 0 8",
        "c=IN IP4 0.0.0.0",
        "a=rtpmap:0 PCMU/8000",
        "a=rtpmap:8 PCMA/8000",
        "a=mid:audio",
        "a=sendrecv",
        "a=rtcp-mux",
        "a=rtcp:9 IN IP4 0.0.0.0",
    ]
)
sample_video_track_desc = "\n".join(
    [
        "m=video 9 UDP/TLS/RTP/SAVPF 96",
        "c=IN IP4 0.0.0.0",
        "a=mid:video",
        "a=rtcp:9 IN IP4 0.0.0.0",
        "a=rtcp-mux",
        "a=rtpmap:96 VP8/90000",
    ]
)



if __name__ == "__main__":
    unittest.main()
