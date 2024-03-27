import logging
import re

import gi
import libdatachannel

from gajim.common import app

from . import codec_util
gi.require_version("Gst", "1.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gst, GLib



from . import adhoc_async

libdatachannel.threadsafe_scheduler = GLib.idle_add



"""
ContentHolder
    Content(mid='audio')
        libdatachannel.PeerConnection
        libdatachannel.Track
        IncomingContentPiece
              Gst.Pipe
        OutgoingContentPiece
              Gst.Pipe
    Content(mid='video')
        ...
"""
log = logging.getLogger("app.c.jingle_session.content")


class ContentHolder:
    """
    Handles everything related to Audio/Video but doesn't handle sessions or user interface.
    If a stanza has been passed to it, accepts it on faith (rejecting a call should be done outside).
    Deals exclusively in sdp, no xml at all.

    If we initiate:
    send_session_initiate_somehow(await ch.initiate())
    ch.on_session_accept(get_session_initiate_somehow())

    if they initiate:
    send_session_accept_somehow(await ch.accept(get_session_initiate_somehow()))
    """

    def __init__(self, track_open_cb=None):
        # self.contents = {}  # mid: Content
        self.contents = {}
        self.local_candidate_queue = adhoc_async.Queue()
        self.ice_servers = []
        self.new_content_cb = None
        self.track_open_cb = None
        self.content_cb = None
        self._initiative = None

    def add_content(self, mid, content):
        self.contents[mid] = content
        content.pc.local_candidate_callback = (
            lambda cand, media: self.local_candidate_queue.put_nowait(
                (cand, media)
            )
        )
        self.content_cb and self.content_cb(content)

    def add_contents_from_types(self, content_types):
        for c in content_types:
            self.add_content(
                c, Content(media=c, mid=c, ice_servers=self.ice_servers)
            )

    async def initiate(
            self,
            content_types=("audio"),
    ):
        if not self.contents:
            self.add_contents_from_types(content_types)
        self._initiative = await adhoc_async.gather(
            *[c.set_local_description() for c in self.contents.values()]
        )
        return self._initiative

    def add_contents_from_split_sdp(self, incoming_split_sdp):
        """
        Initializes Content objects but doesn't yet initialize the actual connections.
        Ok to call before a session is accepted.
        """
        assert not self.contents

        for sdp in incoming_split_sdp:
            mid = re.search("a=mid:(\S+)", sdp)[1]
            media = re.search("m=(\S+)", sdp)[1]
            self.add_content(mid, Content(mid=mid, media=media, ice_servers=self.ice_servers))

    async def accept(self, incoming_split_sdp):
        self.add_contents_from_split_sdp(incoming_split_sdp)
        return await adhoc_async.gather(
            *[
                c.set_remote_description(desc)
                for c, desc in zip(self.contents.values(), incoming_split_sdp)
            ]
        )

    def on_session_accept(self, session_accept_split_sdp):
        for sdp in session_accept_split_sdp:
            mid = re.search("a=mid:(.*)", sdp)[1]
            self.contents[mid].set_remote_description_answer(sdp)

    async def play(self):
        try:
            async with adhoc_async.MyNursery() as n:
                for c in self.contents:
                    n.start_soon(self.contents[c].play())
                await adhoc_async.MyFuture()
        except adhoc_async.CancelledError:
            raise

    async def add_remote_candidate(self, cand_sdp, mid):
        await self.contents[mid].add_remote_candidate(cand_sdp)

    def find_content_by_media_type(self, media):
        for c in self.contents.values():
            if c.media == media:
                return c


class OutgoingContentPiece:
    """
    Handles sending audio/video as well as displaying the user's own video to himself.

    Usage:
    piece=OutgoingContentPiece('video')
    somehow_package_widget_with_gtk(piece.get_self_widget())
    self_video_play_task=MyTask(piece.play_self_video())
    video_play_task=MyTask(piece.play(track))
    self_video_play_task.cancel()
    video_play_task.cancel()
    """

    preferred_codecs = {
        "audio": ["opus", "PCMU", "PCMA", "G722"],
        "video": ["VP8"],
    }

    @classmethod
    def for_media(cls, media):
        return {'audio': AudioOutgoingContentPiece, 'video': VideoOutgoingContentPiece}[media]

    def __init__(self, media="audio", in_source_name=None):
        self.in_source_bin_desc = (
            in_source_name
            if in_source_name
            else {
                "audio": app.settings.get("audio_input_device"),
                "video": app.settings.get("video_input_device"),
            }[media]
        )
        self.media = media
        pipe_desc = f'{self.in_source_bin_desc} name="mysrc" ! tee name=t'

        self.pipe = Gst.parse_launch(pipe_desc)
        self._players = 0

        # Awaited inside play() to cancel myself from on_new_sample
        self._forever = adhoc_async.MyFuture()
        self.track = None
        self.appsink = None

    def on_new_sample(self, sink):
        sample = sink.emit("pull-sample")
        buf = sample.get_buffer()
        res = buf.extract_dup(0, buf.get_size())
        try:
            self.track.send_message(res)
        except libdatachannel.Failure:
            self._forever.cancel()
        return Gst.FlowReturn.OK

    @staticmethod
    def _get_full_encode_bin_description(encode_bin_description):
        """Subclass can add an extra element"""
        return f"name=decoder_bin queue ! {encode_bin_description} ! appsink name=myappsink emit-signals=True"

    async def play(self, track):
        self.track = track
        media = self.media
        codecs_in_sdp = re.findall(
            r"a=rtpmap:\d+ (.*?)/\d+/?\d+?", self.track.track_description
        )
        for codec in self.preferred_codecs[media]:
            if codec in codecs_in_sdp:
                break
        else:
            raise ValueError("No supported codec")

        encode_bin_description = codec_util.get_encode_bin_description(
            media, codec, self.track.track_description
        )
        self.pipe.set_state(Gst.State.NULL)
        encoder_bin = Gst.parse_bin_from_description(
            self._get_full_encode_bin_description(encode_bin_description),
            1,
        )
        self.pipe.add(encoder_bin)

        self.pipe.get_by_name("t").link(encoder_bin)
        self.appsink = self.pipe.get_by_name("myappsink")
        self.appsink.connect("new-sample", self.on_new_sample)
        self.pipe.set_state(Gst.State.PLAYING)

        try:
            await self._forever

        except adhoc_async.CancelledError:
            self.pipe.set_state(Gst.State.NULL)
            raise

class AudioOutgoingContentPiece(OutgoingContentPiece):
    def __init__(self, in_source_name=None):
        super().__init__('audio', in_source_name)

    def _get_full_encode_bin_description(self, encode_bin_description):
        return f"name=decoder_bin queue ! {encode_bin_description} ! rtpdtmfmux name=mux ! appsink name=myappsink emit-signals=True rtpdtmfsrc name=dtmf ! mux."

    def dtmf_press(self, number):
        self.pipe.send_event(self._new_dtmf_event(number, True))

    def dtmf_release(self):
        self.pipe.send_event(self._new_dtmf_event(1, False))

    @classmethod
    def _new_dtmf_event(cls, key, start):
        st = Gst.Structure.new_empty("dtmf-event")
        st.set_value("type", 1)
        st.set_value("number", cls._get_dtmf_event_number(key))
        st.set_value("volume", 100)
        st.set_value("start", start)
        return Gst.Event.new_custom(Gst.EventType.CUSTOM_UPSTREAM, st)

    @staticmethod
    def _get_dtmf_event_number(key):
        try:
            return int(key)
        except ValueError:
            return {"*": 10, "#": 11, "A": 12, "B": 13, "C": 14, "D": 15}


class VideoOutgoingContentPiece(OutgoingContentPiece):
    def __init__(self, in_source_name=None):
        super().__init__('video', in_source_name)
        self._self_sink = None
        self._self_widget = None

    def get_self_widget(self):
        """Get the widget to display the user's own video"""
        if not self._self_sink:
            self._self_sink = Gst.parse_bin_from_description(
                'name=gtkbin queue ! glsinkbin sync=false sink="gtkglsink name=gtkglsink0" name=glsinkbin0',
                1,
            )
            self._self_widget = self._self_sink.get_by_name("glsinkbin0").get_property("sink").get_property("widget")
        return self._self_widget

    async def play_self_video(self):
        """Display the user's own video"""
        if not self._self_sink:
            self.get_self_widget()
        try:
            self.pipe.set_state(Gst.State.NULL)
            self.pipe.add(self._self_sink)
            self.pipe.get_by_name("t").link(self._self_sink)
            self._players += 1
            self.pipe.set_state(Gst.State.PLAYING)
            await adhoc_async.MyFuture()
            self.pipe.get_by_name("t").unlink(self._self_sink)
        except adhoc_async.CancelledError:
            self.pipe.get_by_name("t").unlink(self._self_sink)
            self._self_sink.set_state(Gst.State.NULL)
            self.pipe.remove(self._self_sink)
            self._players -= 1
            if self._players == 0:
                self.pipe.set_state(Gst.State.NULL)
            raise


class IncomingContentPiece:
    def __init__(self, media="audio", out_sink_name=None):
        self.out_sink_name = (
                out_sink_name
                or {
                    "video": 'glsinkbin sync=false sink="gtkglsink name=gtkglsink0" name=glsinkbin0',
                    "audio": app.settings.get("audio_output_device"),
                }[media]
        )

        """
        We want something like
        appsrc ! rtpbin ! rtppcmudepay ! mulawdec ! autoaudiosink
        But everything after rtpbin is subject to change 
        *after* the pipe has been created, which means we can't use the convenient parse_launch.
        """
        self.pipe = Gst.Pipeline()
        # Create and add appsrc
        self._appsrc = Gst.ElementFactory.make("appsrc", f"appsrc-{id(self)}")
        self._appsrc.sync = True
        self._appsrc.props.do_timestamp = True
        self._appsrc.props.format = Gst.Format.TIME
        self._appsrc.props.is_live = True
        self.volume_bin = Gst.ElementFactory.make('volume')
        self.pipe.add(self.volume_bin)
        self.pipe.add(self._appsrc)
        # Create and add rtpbin
        self._rtp_bin = Gst.parse_bin_from_description(
            "rtpbin name=_rtp_bin", 1
        )
        self.pipe.add(self._rtp_bin)
        # Without this line self._rtp_bin.connect("request-pt-map", ...) won't work
        self._rtp_bin = self.pipe.get_by_name("_rtp_bin")

        self._rtp_bin.connect("request-pt-map", self._on_request_pt_map)
        self._appsrc.link_pads(None, self._rtp_bin, "recv_rtp_sink_0")
        self._rtp_bin.connect("pad-added", self._on_gst_pad_added)

        self._output_sink = Gst.parse_bin_from_description(
            self.out_sink_name, True
        )

    def get_widget(self):
        """Get incoming video widget"""
        return (
            self._output_sink.get_by_name("glsinkbin0")
            .get_property("sink")
            .get_property("widget")
        )

    def _on_request_pt_map(self, rtp_bin, session, pt: int):
        self.pt = pt
        media = re.search(r"m=(\S+)", self.track.track_description).group(1)
        encoding_name, clock_rate = re.search(
            f"a=rtpmap:{pt} (.*)/(.*)", self.track.track_description
        ).groups()

        caps = Gst.Caps.from_string(
            f"application/x-rtp,media={media},payload={pt},clock-rate={clock_rate},\
        encoding-name={encoding_name}"
        )

        return caps

    def on_message(self, message):
        self._appsrc.emit("push-buffer", Gst.Buffer.new_wrapped(message))

    def _on_gst_pad_added(self, bin_, pad):
        codec_name = re.search(
            f"a=rtpmap:{self.pt} (.+)/(\d+)/?(\d+)?",
            self.track.track_description,
        ).group(1)

        media = re.search(r"m=(\S+)", self.track.track_description).group(1)
        bin_desc = codec_util.get_decode_bin_description(
            media, codec_name, self.track.track_description
        )
        """
        self.receiver_sink = Gst.parse_bin_from_description(
            f"{bin_desc} ! {self.out_sink_name} name=output",
            # results in something like:
            # f"queue ! rtppcmudepay ! mulawdec ! audioconvert ! {self.out_sink_name}",
            True,
        )"""
        self.receiver_sink = Gst.parse_bin_from_description(
            f"{bin_desc}",
            # results in something like:
            # f"queue ! rtppcmudepay ! mulawdec ! audioconvert ! {self.out_sink_name}",
            True,
        )
        self.pipe.add(self.receiver_sink)
        self._rtp_bin.link_pads(pad.name, self.receiver_sink, "sink")
        self.pipe.add(self._output_sink)
        self.receiver_sink.link(self._output_sink)

        self.receiver_sink.sync_state_with_parent()
        self._output_sink.sync_state_with_parent()

    async def _read_track_message(self):
        f = adhoc_async.MyFuture()
        self.track.available_callback = f.set_result
        try:
            # await adhoc_async.MyFuture()
            await f
        except adhoc_async.CancelledError:
            self.track.available_callback = None
            raise
        return self.track.receive_message()

    async def play(self, track):
        self.track = track
        self.track.message_callback = self.on_message
        self.pipe.set_state(Gst.State.PLAYING)

        try:
            await adhoc_async.MyFuture()
        except adhoc_async.CancelledError:
            self.pipe.set_state(Gst.State.NULL)
            self.track.message_callback = None
            raise

class Content:
    """
    This could be divided into two classes (for sessions initiated by us and by peer)
    
    Use:
    Initiator:
    c = Content()
    c.set_local_description(lambda local_desc_sdp: send_local_desc_somehow())
    c.set_remote_description(get_remote_description_somehow())

    Acceptor:
    c = Content()
    c.from_remote(get_remote_description_somehow(), lambda local_desc_sdp: send_local_desc_somehow())

    For both cases, track_open is set when the track is open (there's only one track per connection).
    """

    def __init__(self, media="audio", mid=None, ice_servers=()):
        self.pc = libdatachannel.PeerConnection(
            ice_servers=ice_servers,
            # ice_servers=["stun://stun.iptel.org", "stun://stun.softjoys.com"]
        )

        self.track = None
        self.media = media
        assert self.media in ["audio", "video"]
        self.mid = mid or media
        self.track_open = adhoc_async.MyFuture()

        # local candidates logic
        self.local_candidate_queue = adhoc_async.Queue()
        self.pc.local_candidate_callback = (
            lambda cand, media: self.local_candidate_queue.put_nowait(
                (cand, media)
            )
        )

        # remote candidates can only be passed to self.pc after this
        self._remote_description_set_f = adhoc_async.MyFuture()
        self.outgoing = OutgoingContentPiece.for_media(self.media)()
        self.incoming = IncomingContentPiece(self.media)

        self.incoming_f = adhoc_async.MyFuture()
        self.outgoing_f = adhoc_async.MyFuture()

    async def play(self):
        await self.track_open
        async with adhoc_async.MyNursery() as n:
            n.start_soon(self.outgoing.play(self.track))
            n.start_soon(self.incoming.play(self.track))

    async def add_remote_candidate(self, candidate_sdp):
        self.pc.add_remote_candidate(candidate_sdp, self.mid)


    async def set_local_description(self):
        if self.media == "audio":
            track_description = "\n".join(
                [
                    "audio 9 UDP/TLS/RTP/SAVPF 9 96",
                    # "a=rtpmap:0 PCMU/8000",
                    "a=rtpmap:9 G722/8000",
                    # "a=rtpmap:0 PCMU/8000",
                    f"a=mid:{self.mid}",
                    "a=sendrecv",
                    "a=rtpmap:96 telephone-event/8000",
                    "a=rtcp-mux",
                ]
            )
        elif self.media == "video":
            track_description = "\n".join(
                [
                    "video 9 UDP/TLS/RTP/SAVPF 96",
                    f"a=mid:{self.mid}",
                    "c=IN IP4 0.0.0.0",
                    "a=rtpmap:96 VP8/90000" "a=sendrecv",
                    "a=rtcp-mux",
                    "a=rtcp:9 IN IP4 0.0.0.0",
                ]
            )
        self.track = self.pc.add_track(track_description)
        self.track.open_callback = lambda: self.track_open.set_result(self)
        f = adhoc_async.MyFuture()

        def on_gathering_state(st):
            if st != libdatachannel.GatheringState.GATHERING_COMPLETE:
                return
            f.set_result(self.pc.local_description.replace("\r\n", "\n"))

        self.pc.gathering_state_change_callback = on_gathering_state
        self.pc.set_local_description()
        return await f

    def set_remote_description_answer(self, sdp):
        self._remote_description_set_f.set_result(None)
        self.pc.set_remote_description(sdp, "answer")

    async def set_remote_description(self, sdp):
        self.pc.track_callback = self._on_track
        f = adhoc_async.MyFuture()

        def on_gathering_state(st):
            if st != libdatachannel.GatheringState.GATHERING_COMPLETE:
                return
            f.set_result(self.pc.local_description.replace("\r\n", "\n"))

        self.pc.gathering_state_change_callback = on_gathering_state
        self.mid = re.search("a=mid:(.*)", sdp)[1]
        self.media = re.search("m=(\S+)", sdp)[1]
        self.pc.set_remote_description(sdp, "offer")
        self._remote_description_set_f.set_result(None)
        return await f

    def _on_track(self, track):
        if self.track:
            raise ValueError(
                "We only support one track per content. Did you forget to remove <group>?"
            )
        self.track = track
        self.track.open_callback = lambda: self.track_open.set_result(self)


