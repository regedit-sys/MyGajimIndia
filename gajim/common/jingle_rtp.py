# This file is part of Gajim.
#
# Gajim is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published
# by the Free Software Foundation; version 3 only.
#
# Gajim is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Gajim. If not, see <http://www.gnu.org/licenses/>.


# Handles Jingle RTP sessions (XEP 0167)


from __future__ import annotations

from typing import Any
from typing import TypeAlias
from typing import Literal
from typing import ClassVar
from typing import Generator
from typing import Iterable

import os
import sys
import logging
import socket
import subprocess
from collections import deque
from collections.abc import Callable
from collections.abc import Iterator
from datetime import datetime

import attrs
import nbxmpp
from gi.repository import GLib
from gi.repository import GObject
from nbxmpp.namespaces import Namespace

try:
    from gi.repository import Farstream
    from gi.repository import Gst
except Exception:
    pass

from gajim.common import app
from gajim.common import configpaths
from gajim.common.i18n import _
from gajim.common.helpers import TlsCredentials
from gajim.common.helpers import TlsCertificate
from gajim.common.jingle_content import contents
from gajim.common.jingle_content import JingleContent
from gajim.common.jingle_content import JingleContentSetupException
from gajim.common.jingle_session import FailedApplication
from gajim.common.jingle_session import JingleSession
from gajim.common.jingle_transport import JingleTlsFingerprint
from gajim.common.jingle_transport import JingleTlsRole
from gajim.common.jingle_transport import JingleTransport
from gajim.common.jingle_transport import JingleTransportICEUDP

log = logging.getLogger('gajim.c.jingle_rtp')

_fs_codec_props = (
    'id',
    'media_type',
    'encoding_name',
    'clock_rate',
    'channels',
    'minimum_reporting_interval',
    'feedback_params',
    'optional_params',
)

_fs_candidate_props = (
    'foundation',
    'component_id',
    'priority',
    'proto',
    'type',
    'ip',
    'port',
    'base_ip',
    'base_port',
    'username',
    'password',
    'ttl',
)

NAMESPACE_RTCP_FB = 'urn:xmpp:jingle:apps:rtp:rtcp-fb:0'


def dump_gobject(obj) -> str:
    if isinstance(obj, GObject.GEnum):
        return obj.value_nick
    elif hasattr(obj, 'to_string'):
        return obj.to_string()
    else:
        return str(obj)


def dump_codec(codec: Farstream.Codec) -> str:
    props_str = ' '.join(
        f'{p}={dump_gobject(getattr(codec, p))}'
        for p
        in _fs_codec_props
    )
    return f'<Farstream.Codec {props_str}>'


def dump_candidate(cand: Farstream.Candidate) -> str:
    props_str = ' '.join(
        f'{p}={dump_gobject(getattr(cand, p))}'
        for p
        in _fs_candidate_props
    )
    return f'<Farstream.Candidate {props_str}>'
    pass


@attrs.define(kw_only=True, frozen=True)
class CodecKey:
    payload_type: frozenset[(str, str)]
    parameters: frozenset[(str, str)]
    rtcp_fb: frozenset[frozenset[(str, str)]]
    rtcp_fb_trr_int: int|None

    @classmethod
    def from_node(cls, node: nbxmpp.Node) -> CodecKey:
        if node.getName() != 'payload-type':
            e = RuntimeError(f'wrong payload-type node name: {node.getName()}')
            e.add_note(str(node))
            raise e
        if node.data:
            e = RuntimeError(f'wrong payload-type node (has data)')
            e.add_note(str(node))
            raise e
        payload_type = frozenset(
            (k, v)
            for k, v
            in node.attrs.items()
        )

        def parse_parameters(node: nbxmpp.Node) -> Generator[tuple[str, str]]:
            for child in node.getTags('parameter'):
                if child.attrs.keys() != {'name', 'value'}:
                    e = RuntimeError(f'wrong payload parameter attrs: {child.attrs}')
                    e.add_note(str(child))
                    raise e
                if child.data or child.kids:
                    e = RuntimeError(f'wrong payload parameter node (has data or kids)')
                    e.add_note(str(child))
                    raise e
                yield child.attrs['name'], child.attrs['value']
        parameters = frozenset(parse_parameters(node))

        def parse_rtcp_fb(node: nbxmpp.Node) -> Generator[frozenset[tuple[str, str]]]:
            for child in node.getTags('rtcp-fb', namespace=NAMESPACE_RTCP_FB):
                yield frozenset(
                    (k, v)
                    for k, v
                    in child.attrs.items()
                )
        rtcp_fb = frozenset(parse_rtcp_fb(node))

        rtcp_fb_trr_int = None
        for child in node.getTags('rtcp-fb-trr-int', namespace=NAMESPACE_RTCP_FB):
            rtcp_fb_trr_int = int(child.attrs['value'])

        return cls(
            payload_type=payload_type,
            parameters=parameters,
            rtcp_fb=rtcp_fb,
            rtcp_fb_trr_int=rtcp_fb_trr_int,
        )

    def __str__(self):
        payload_str = ' '.join(
            f'{k}={v}'
            for k, v
            in sorted(self.payload_type)
        )
        parameters_str = ' '.join(
            f'{k}={v}'
            for k, v
            in sorted(self.parameters)
        )
        if parameters_str:
            return f'<CodecKey {payload_str} [{parameters_str}]>'
        else:
            return f'<CodecKey {payload_str}>'


JingleRTPMedia: TypeAlias = Literal['audio', 'video']


@attrs.define(kw_only=True)
class RtcpFeedbackItem:
    type: str|None
    subtype: str|None
    extra_params: dict[str, str]

    def get_fs_type(self) -> str:
        return self.type if self.type is not None else ''

    def get_fs_subtype(self) -> str:
        return self.subtype if self.subtype is not None else ''

    def get_fs_extra_params(self) -> str:
        return ' '.join(
            f'{k}={v}'
            for k, v
            in self.extra_params.items()
        )

    def get_node(self) -> nbxmpp.Node:
        attrs = dict()
        if self.type is not None:
            attrs['type'] = self.type
        if self.subtype is not None:
            attrs['subtype'] = self.subtype
        attrs.update(self.extra_params)
        node = nbxmpp.Node(
            tag='rtcp-fb',
            attrs=attrs,
        )
        node.setNamespace(NAMESPACE_RTCP_FB)
        return node

    @classmethod
    def from_node(cls, node: nbxmpp.Node) -> RtcpFeedbackItem:
        if node.getName() != 'rtcp-fb':
            e = RuntimeError(f'wrong rtcp-fb node name: {node.getName()}')
            e.add_note(str(node))
            raise e
        if node.getNamespace() != NAMESPACE_RTCP_FB:
            e = RuntimeError(f'wrong rtcp-fb node namespace: {node.getNamespace()}')
            e.add_note(str(node))
            raise e
        node_attrs = node.getAttrs()
        type = node_attrs.pop('type', None)
        subtype = node_attrs.pop('subtype', None)
        extra_params = node_attrs
        return cls(
            type=type,
            subtype=subtype,
            extra_params=extra_params,
        )

    @classmethod
    def from_farstream(cls, param: Farstream.FeedbackParameter) -> RtcpFeedbackItem:
        type = param.type or ''
        subtype = param.subtype or ''
        extra_params = {
            k: v
            for k, v
            in (
                item.split('=', maxsplit=1)
                for item
                in param.extra_params.split(' ')
            )
        }
        return cls(
            type=type,
            subtype=subtype,
            extra_params=extra_params,
        )


@attrs.define(kw_only=True)
class JingleRTPOptions:
    dtls: bool = False


class JingleRTPContent(JingleContent):
    farstream_media: Farstream.MediaType
    pipeline: Gst.Pipeline | None
    src_bin: Gst.Bin | None
    sink: Gst.Element | None
    stream_fail_count: int
    candidates_ready: bool

    conference: Farstream.Conference | None
    funnel: Gst.Element | None
    p2psession: Farstream.Session | None
    p2pstream: Farstream.Stream | None

    options: JingleRTPOptions
    our_tls: TlsCredentials | None
    peer_tls: TlsCertificate | None
    got_rtcp_mux: bool
    sent_rtcp_mux: bool
    completed_rtcp_mux: bool

    available_gst_plugins: list[str]

    own_codecs: set[CodecKey]

    def __init__(self,
                 session: JingleSession,
                 media: str,
                 transport: JingleTransport | None = None,
                 options: JingleRTPOptions | None = None,
                 ) -> None:
        if transport is None:
            transport = JingleTransportICEUDP(None)
        JingleContent.__init__(self, session, transport, None)
        self.media = media
        self._dtmf_running = False
        self.farstream_media = {
            'audio': Farstream.MediaType.AUDIO,
            'video': Farstream.MediaType.VIDEO
        }[media]

        self.pipeline = None
        self.src_bin = None
        self.sink = None
        self.stream_fail_count = 0

        self.candidates_ready = False  # True when local candidates are prepared

        # TODO
        self.conference = None
        self.funnel = None
        self.p2psession = None
        self.p2pstream = None

        self.options = options

        self.our_tls = None
        self.peer_tls = None
        self.got_rtcp_mux = None
        self.sent_rtcp_mux = None
        self.completed_rtcp_mux = None

        self.available_gst_plugins: list[str] = []

        self.own_codecs = set()

        self.callbacks['session-initiate'] += [self.__on_remote_codecs]
        self.callbacks['content-add'] += [self.__on_remote_codecs]
        self.callbacks['description-info'] += [self.__on_remote_codecs]
        self.callbacks['content-accept'] += [self.__on_remote_codecs]
        self.callbacks['session-accept'] += [self.__on_remote_codecs]
        self.callbacks['session-terminate'] += [self.__stop]
        self.callbacks['session-terminate-sent'] += [self.__stop]

    def setup(self):
        self._debug_gst()

        self.available_gst_plugins = [
            plugin.get_name()
            for plugin
            in Gst.Registry.get().get_plugin_list()
        ]

        if self.options is None:
            # FIXME this is ugly, breaks layering
            self.options = \
                self.session.connection.get_module('Jingle').get_av_options(
                    jids=[self.session.peerjid]
                )

        if self.options.dtls:
            self.setup_dtls()

        self.setup_stream()

    def update_rtcp_mux(self):
        if self.completed_rtcp_mux:
            return
        if not self.p2psession or not self.p2pstream:
            return

        # Technically, we should only allow demux if both agreed,
        # but we are not doing full state tracking anyway
        if self.got_rtcp_mux:
            print(f"XXX: rtcp-mux: enabling recv")
            self.p2psession.set_property('recv-rtcp-demux', True)
        else:
            print(f"XXX: rtcp-mux: NOT enabling recv ({self.got_rtcp_mux=}")

        if self.got_rtcp_mux and self.sent_rtcp_mux:
            print(f"XXX: rtcp-mux: enabling send")
            self.p2pstream.set_property('send-rtcp-mux', True)
        else:
            print(f"XXX: rtcp-mux: NOT enabling send ({self.got_rtcp_mux=}, {self.sent_rtcp_mux=})")

        # if both sides decided, do not return here
        if self.got_rtcp_mux is not None \
                and self.sent_rtcp_mux is not None:
            self.completed_rtcp_mux = True

    def dtls_role(self) -> JingleTlsRole:
        if self.wecreated():
            return JingleTlsRole.ActPass
        else:
            return JingleTlsRole.Active

    def setup_dtls(self):
        print(f"XXX: content({id(self):#X}.setup_dtls() called")
        assert not self.negotiated

        # FIXME: if not self.options.dtls but we have peer_fingerprint, try to upgrade us
        if not self.options.dtls and isinstance(self.transport, JingleTransportICEUDP) and self.transport.peer_fingerprint:
            log.warning(f"DTLS not enabled, ignoring peer fingerprint")
            return

        if not self.options.dtls:
            return

        if not isinstance(self.transport, JingleTransportICEUDP):
            log.error(f"DTLS only supported for ICE-UDP, have {self.transport}")
            return

        if self.our_tls is None:
            print(f"XXX: content({id(self):#X}.setup_dtls(): generating DTLS credentials")
            self.our_tls = TlsCredentials.generate()
            self.transport.our_fingerprint = JingleTlsFingerprint.from_obj(
                self.our_tls.fingerprint(),
                self.dtls_role(),
            )

    def dtls_ready(self) -> bool:
        if not isinstance(self.transport, JingleTransportICEUDP):
            log.error(f"DTLS only supported for ICE-UDP, have {self.transport}")
            return False
        if not self.options.dtls:
            if self.transport.our_fingerprint:
                log.warning("DTLS not enabled, but we have sent a fingerprint -- things will break")
            elif self.transport.peer_fingerprint:
                log.warning("DTLS not enabled, but peer sent us a fingerprint -- ignoring")
            return False
        if not self.transport.our_fingerprint:
            # TODO: convert into hard error
            log.warning("DTLS enabled, but we have not sent a fingerprint (why?) -- rejecting DTLS")
            return False
        elif not self.transport.peer_fingerprint:
            # FIXME: this needs to be fixed with better Jingle state machine
            #        we should not be calling setup_stream() until the whole session-initiate stanza is parsed
            log.warning("DTLS enabled, but peer has not sent us a fingerprint -- continuing")
        return True

    def _on_peer_pem(self, session: Farstream.Session, pspec: GObject.ParamSpec):
        print(f"XXX: content({id(self):#X}._on_peer_pem()")
        assert isinstance(self.transport, JingleTransportICEUDP)

        peer_pem = session.get_property(pspec.name)
        self.peer_tls = TlsCertificate.from_pem(peer_pem)

        print("\n".join([
            f"XXX: content({id(self):#X}._on_peer_pem():",
            f"reported: {self.transport.peer_fingerprint.get_hex()}",
            f"actual:   {self.peer_tls.fingerprint().get_hex()}",
        ]))

    def _setup_stream(self,
                     on_src_pad_added: Callable[[Farstream.Stream,
                                                 Gst.Pad,
                                                 Farstream.Codec], None]
                     ) -> None:

        print(f"XXX: content({id(self):#x}).setup_stream()")

        # pipeline and bus
        self.pipeline = Gst.Pipeline()
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect('message', self._on_gst_message)

        # conference
        self.conference = Gst.ElementFactory.make('fsrtpconference', None)
        if self.dtls_ready():
            print(f"XXX: content({id(self):#x}).setup_stream(): DTLS prepared, enabling")
            self.conference.set_property("dtls", True)

        self.pipeline.add(self.conference)
        self.funnel = None

        self.p2psession = self.conference.new_session(self.farstream_media)
        if self.dtls_ready():
            print(f"XXX: content({id(self):#x}).setup_stream(): DTLS prepared, setting properties")
            assert isinstance(self.transport, JingleTransportICEUDP)
            self.p2psession.set_property("dtls-is-client", not self.wecreated())
            self.p2psession.set_property("dtls-pem", self.our_tls.pem())
            self.p2psession.connect('notify::dtls-peer-pem', self._on_peer_pem)

        participant = self.conference.new_participant()
        # FIXME: Consider a workaround, here...
        # pidgin and telepathy-gabble don't follow the XEP, and it won't work
        # due to bad controlling-mode

        params = {'controlling-mode': self.session.weinitiate, 'debug': False, 'ice-tcp': False}

        stun_server, stun_port = None, None
        if (stuns := self.session.connection.get_module('Jingle')._stun_servers):
            stun_server = stuns[0].host
            stun_port = stuns[0].port
        elif app.settings.get('use_stun_server'):
            stun_server = app.settings.get('stun_server')

        if stun_server:
            try:
                ip = socket.getaddrinfo(stun_server, 0, socket.AF_UNSPEC,
                                        socket.SOCK_STREAM)[0][4][0]
            except socket.gaierror as e:
                log.warning('Lookup of stun ip failed: %s', str(e))
            else:
                params['stun-ip'] = ip
                if stun_port:
                    params['stun-port'] = stun_port

        self.p2pstream = self.p2psession.new_stream(
            participant,
            Farstream.StreamDirection.BOTH)
        self.p2pstream.connect('src-pad-added', on_src_pad_added)
        self.p2pstream.set_transmitter_ht('nice', params)

        # FIXME: we need to set this (at least the send-rtcp-mux part) before
        #        creating the transmitter and gathering candidates, but this
        #        call is a no-op at this stage because we can only decide once
        #        both peers exchanged their contents (which always happens later
        #        because setup and thus setup_stream() is called when adding
        #        the content prior to running the state machine)
        self.update_rtcp_mux()

    def _debug_gst(self):
        if 'GST_DEBUG' in os.environ:
            gst_debugstr = os.environ['GST_DEBUG']
            print(f"XXX: GST_DEBUG={gst_debugstr}")
            try:
                gst_debuglevel = {
                    v.value_nick: v
                    for k, v in Gst.DebugLevel.__enum_values__.items()
                }[gst_debugstr]
                print(f"XXX: GST_DEBUG={gst_debugstr}: setting Gstreamer debug level to {gst_debuglevel}")
                Gst.debug_set_default_threshold(gst_debuglevel)
            except:
                print(f"XXX: GST_DEBUG={gst_debugstr}: invalid debug level")

    def _dump_pipeline(self, name: str):
        if 'GST_DEBUG_DUMP_DOT_DIR' in os.environ:
            debug_dir = os.environ.get('GST_DEBUG_DUMP_DOT_DIR')
            os.makedirs(debug_dir, exist_ok=True)
            timestamp = datetime.now().strftime('%m-%d-%Y-%H-%M-%S')
            name = f'{name}-graph-{timestamp}'
            name_dot = os.path.join(debug_dir, f'{name}.dot')
            name_png = os.path.join(debug_dir, f'{name}.png')
            data = Gst.debug_bin_to_dot_data(self.pipeline, Gst.DebugGraphDetails.ALL)
            with open(name_dot, 'w') as f:
                f.write(data)
            try:
                subprocess.run(
                    ['dot', '-Tpng', name_dot, f'-o{name_png}'],
                    check=True,
                    stdout=sys.stderr,
                )
                os.unlink(name_dot)
            except (FileNotFoundError, subprocess.CalledProcessError):
                log.error('Could not save pipeline graph. Make sure '
                          'graphviz is installed.')
                try:
                    os.unlink(name_png)
                except FileNotFoundError:
                    pass

    def setup_stream(self):
        ...

    def is_ready(self) -> bool:
        return JingleContent.is_ready(self) and self.candidates_ready

    def make_bin_from_config(self,
                             config_key: str,
                             pipeline: str,
                             text: str
                             ) -> Gst.Bin | None:
        pipeline = pipeline % app.settings.get(config_key)
        log.debug('Pipeline: %s', str(pipeline))
        try:
            gst_bin = Gst.parse_bin_from_description(pipeline, True)
            return gst_bin
        except GLib.Error as err:
            log.error('Couldn’t set up %s. Check your '
                      'configuration. Pipeline: %s'
                      'Error: %s', text, pipeline, err)
            raise JingleContentSetupException

    def on_remote_candidates(self):
        # FIXME: connectivity should not be established yet
        # Instead, it should be established after session-accept!
        print(f"XXX: content({id(self):#x}).on_remote_candidates()")
        if self.sent and self.transport.remote_candidates:
            print(f"XXX: content({id(self):#x}).on_remote_candidates(): adding candidates:")
            for c in self.transport.remote_candidates:
                print(f"XXX:  - {dump_candidate(c)}")
            self.p2pstream.add_remote_candidates(self.transport.remote_candidates)
            self.transport.remote_candidates = []
        if not self.negotiated and isinstance(self.transport, JingleTransportICEUDP) and self.transport.peer_fingerprint:
            print(f"XXX: content({id(self):#x}).on_remote_candidates(): DTLS fingerprint received")
            self.setup_dtls()

    def batch_dtmf(self, events: list[str]) -> None:
        '''
        Send several DTMF tones
        '''
        if self._dtmf_running:
            raise Exception('There is a DTMF batch already running')
        d_events = deque(events)
        self._dtmf_running = True
        self.start_dtmf(d_events.popleft())
        GLib.timeout_add(500, self._next_dtmf, d_events)

    def _next_dtmf(self, events: deque[str]):
        self.stop_dtmf()
        if events:
            self.start_dtmf(events.popleft())
            GLib.timeout_add(500, self._next_dtmf, events)
        else:
            self._dtmf_running = False

    def start_dtmf(self, key: str) -> None:
        if key == 'star':
            event = Farstream.DTMFEvent.STAR
        elif key == 'pound':
            event = Farstream.DTMFEvent.POUND
        else:
            event = int(key)
        self.p2psession.start_telephony_event(event, 2)

    def stop_dtmf(self) -> None:
        self.p2psession.stop_telephony_event()

    def _fill_content(self, content: nbxmpp.Node, *, is_description_info: bool = False) -> None:
        print(f"XXX: content({id(self):#x}._fill_content(is_description_info={is_description_info})")
        codecs = {
            CodecKey.from_node(codec): codec
            for codec
            in self.iter_codecs()
        }
        codecs_removed = self.own_codecs - codecs.keys()
        if is_description_info and not codecs_removed:
            codecs_payload = [
                node
                for tag, node
                in codecs.items()
                if tag not in self.own_codecs
            ]
        else:
            codecs_payload = list(codecs.values())

        if self.own_codecs != codecs.keys():
            print(f"XXX: old codecs:")
            for k in sorted(self.own_codecs, key=str):
                print(f"XXX:  - {k}")
            print(f"XXX: new codecs:")
            for k, v in sorted(codecs.items(), key=lambda item: str(item[0])):
                print(f"XXX:  - {k} = {v}")
        if codecs_payload:
            print(f"XXX: sending codecs:")
            for v in codecs_payload:
                print(f"XXX:  - {v}")
            if codecs_removed:
                print(f"XXX:  - ({len(codecs_removed)} codecs removed)")

        self.own_codecs = set(codecs.keys())

        if codecs_payload:
            # either True or None
            if self.got_rtcp_mux is not False and self.sent_rtcp_mux is not False:
                codecs_payload.append(
                    nbxmpp.Node('rtcp-mux')
                )
                self.sent_rtcp_mux = True
                print(f"XXX: rtcp-mux: sending")
            elif self.got_rtcp_mux is False:
                self.sent_rtcp_mux = False
                print(f"XXX: rtcp-mux: NOT sending ({self.got_rtcp_mux=}, {self.sent_rtcp_mux=})")
            else:
                print(f"XXX: rtcp-mux: NOT sending, deferring ({self.got_rtcp_mux=}, {self.sent_rtcp_mux=})")
            self.update_rtcp_mux()

            content.addChild(Namespace.JINGLE_RTP + ' description',
                             attrs={'media': self.media},
                             payload=codecs_payload)
        else:
            print(f"XXX: no changed codecs, not appending description node")

    def _setup_funnel(self) -> None:
        print(f"XXX: content({id(self):#x})._setup_funnel()")
        self.funnel = Gst.ElementFactory.make('funnel', None)
        self.pipeline.add(self.funnel)
        self.funnel.link(self.sink)
        self.sink.set_state(Gst.State.PLAYING)
        self.funnel.set_state(Gst.State.PLAYING)

    def _remove_src(self):
        if self.src_bin:
            sink_pad = self.p2psession.get_property('sink-pad')
            self.src_bin.set_state(Gst.State.NULL)
            self.src_bin.get_static_pad('src').unlink(sink_pad)
            self.pipeline.remove(self.src_bin)
            self.src_bin = None

    def _setup_src(self, src: Gst.Bin):
        sink_pad = self.p2psession.get_property('sink-pad')
        self.src_bin = src
        self.pipeline.add(self.src_bin)
        self.src_bin.get_static_pad('src').link(sink_pad)

    def _remove_sink(self):
        assert not self.funnel
        if self.sink:
            self.sink.set_state(Gst.State.NULL)
            self.pipeline.remove(self.sink)
            self.sink = None

    def _setup_sink(self, sink: Gst.Bin):
        assert not self.funnel
        self.sink = sink
        self.pipeline.add(sink)

    def _on_src_pad_added(self,
                          _stream: Farstream.Stream,
                          pad: Gst.Pad,
                          codec: Farstream.Codec
                          ) -> None:
        print(f"XXX: content({id(self):#x})._on_src_pad_added()")
        log.info(f'Source available, using codec: {dump_codec(codec)}')
        if not self.funnel:
            self._setup_funnel()
        pad.link(self.funnel.get_request_pad('sink_%u'))

        self._dump_pipeline(f'{self.media}-src-pad-added')

    _gst_message_fields: ClassVar[dict[str, Iterable[tuple[str, Callable[[Any], str]]]]] = {
        'farstream-error': (
            ('error-no', str),
            ('error-msg', str),
        ),
        'farstream-local-candidates-prepared': (),
        'farstream-codecs-changed': (),
        'farstream-new-active-candidate-pair': (
            ('local-candidate', dump_candidate),
            ('remote-candidate', dump_candidate),
        ),
        'farstream-new-local-candidate': (
            ('candidate', dump_candidate),
        ),
    }
    _gst_error_fields: ClassVar[tuple[str]] = (
        'gerror',
        'debug',
    )

    def _on_gst_message(self, _bus: Gst.Bus, message: Gst.Message) -> None:
        if message.type == Gst.MessageType.ELEMENT:
            structure = message.get_structure()
            name = structure.get_name()

            # determine at which level to print the message
            log_fn = log.error if 'error' in name else log.info

            # determine which fields to print, otherwise print the whole structure
            fields = [
                ('name', name)
            ]
            if (field_names := self._gst_message_fields.get(name)) is not None:
                fields += [
                    (k, conv(structure.get_value(k)))
                    for k, conv
                    in field_names
                ]
            else:
                fields += [
                    ('value', structure.to_string())
                ]

            log_fn(f"GStreamer message:")
            for k, v in fields:
                log_fn(f"  - {k}: {v}")

            if name == 'farstream-new-active-candidate-pair':
                pass
            elif name == 'farstream-recv-codecs-changed':
                pass
            elif name == 'farstream-codecs-changed':
                if self.sent and self.p2psession.props.codecs_without_config:
                    self.send_description_info()
                    if self.transport.all_remote_candidates:
                        # those lines MUST be done after we get info on our
                        # codecs
                        print(f"XXX: content({id(self):#x})._on_gst_message(): re-adding all candidates:")
                        for c in self.transport.all_remote_candidates:
                            print(f"XXX:  - {dump_candidate(c)}")
                        self.p2pstream.add_remote_candidates(
                            self.transport.all_remote_candidates)
                        self.p2pstream.set_property(
                            'direction',
                            Farstream.StreamDirection.BOTH)

            elif name == 'farstream-local-candidates-prepared':
                print(f"XXX: content({id(self):#x}).candidates_ready = True")
                self.candidates_ready = True
                if self.is_ready():
                    self.session.on_session_state_changed(self)
            elif name == 'farstream-new-local-candidate':
                candidate = self.p2pstream.parse_new_local_candidate(message)[1]
                self.transport.candidates.append(candidate)
                if self.sent:
                    # FIXME: Is this case even possible?
                    self.send_candidate(candidate)
            elif name == 'farstream-component-state-changed':
                state = message.get_structure().get_value('state')
                if state == Farstream.StreamState.FAILED:
                    reason = nbxmpp.Node('reason')
                    reason.setTag('failed-transport')
                    self.session.remove_content(self.creator, self.name, reason)
            elif name == 'farstream-error':
                pass

        elif message.type == Gst.MessageType.ERROR:
            self.stream_fail_count += 1

            structure = message.get_structure()

            # determine which fields to print
            fields = [
                ('name', structure.get_name())
            ] + [
                (k, structure.get_value(k))
                for k
                in self._gst_error_fields
            ]

            log.error(f"Gstreamer error (count={self.stream_fail_count}):")
            for k, v in fields:
                log.error(f"  - {k}: {v}")

            self._dump_pipeline(f'{self.media}-error-{self.stream_fail_count}')

            # TODO: Fix it to fallback to videotestsrc anytime an error occur,
            # or raise an error, Jingle way
            # or maybe one-sided stream?
            if self.stream_fail_count == 1:
                log.error(f"Resetting source")
                try:
                    # Attempt to recreate the source
                    self._remove_src()
                    self._setup_src(self.get_src())
                    self.pipeline.set_state(Gst.State.PLAYING)
                    return
                except NotImplementedError:
                    self.stream_fail_count += 1
                    # fallthrough

            if self.stream_fail_count == 2:
                log.error("Switching to fallback source")
                try:
                    self._remove_src()
                    self._setup_src(self.get_fallback_src())
                    self.pipeline.set_state(Gst.State.PLAYING)
                    return
                except NotImplementedError:
                    self.stream_fail_count += 1
                    # fallthrough

            if self.stream_fail_count >= 3:
                reason = nbxmpp.Node('reason')
                reason.setTag('failed-application')
                self.session.remove_content(self.creator, self.name, reason)

    def get_src(self) -> Gst.Bin:
        raise NotImplementedError

    def get_fallback_src(self) -> Gst.Bin:
        src_bin = Gst.parse_bin_from_description(
            '''
            fakesrc is-live=true
            ''',
            ghost_unlinked_pads=True,
        )
        return src_bin

    def on_negotiated(self) -> None:
        print(f"XXX: content({id(self):#x}).on_negotiated()")
        if self.accepted:
            if self.p2psession.get_property('codecs'):
                # those lines MUST be done after we get info on our codecs
                if self.transport.remote_candidates:
                    print(f"XXX: content({id(self):#x}).on_negotiated(): adding candidates:")
                    for c in self.transport.remote_candidates:
                        print(f"XXX:  - {dump_candidate(c)}")
                    self.p2pstream.add_remote_candidates(
                        self.transport.remote_candidates)
                    self.transport.remote_candidates = []
                    # TODO: Farstream.StreamDirection.BOTH only if
                    # senders='both'
                    # self.p2pstream.set_property(
                    #    'direction',
                    #    Farstream.StreamDirection.BOTH)
        JingleContent.on_negotiated(self)

    def __on_remote_codecs(self,
                           _stanza: nbxmpp.Node,
                           content: nbxmpp.Node,
                           _error: nbxmpp.Node | None,
                           _action: str
                           ) -> None:
        '''
        Get peer codecs from what we get from peer
        '''
        print(f"XXX: content({id(self):#x}).__on_remote_codecs()")
        description = content.getTag('description')
        codecs: list[Farstream.Codec] = []

        for param in description.iterTags('rtcp-mux'):
            print(f"XXX: rtcp-mux: received")
            self.got_rtcp_mux = True
            break
        else:
            # either None or False
            if not self.got_rtcp_mux and self.sent_rtcp_mux:
                print(f"XXX: rtcp-mux: NOT received ({self.got_rtcp_mux=}, {self.sent_rtcp_mux=})")
                self.got_rtcp_mux = False
            elif not self.got_rtcp_mux:
                print(f"XXX: rtcp-mux: NOT received, waiting ({self.got_rtcp_mux=}, {self.sent_rtcp_mux=})")
            else:
                print(f"XXX: rtcp-mux: not received, but we have one already")

        # global feedback items per XEP 0293
        # TODO: we have no way to track global feedback items,
        #       yet we MUST return them as-is (i. e. in form of global feedback items)
        feedback_params: list[RtcpFeedbackItem] = []
        for param in description.iterTags('rtcp-fb', namespace=NAMESPACE_RTCP_FB):
            feedback_params.append(RtcpFeedbackItem.from_node(param))

        for codec in description.iterTags('payload-type'):
            print(f"XXX: got codec (tag): {codec}")
            if not codec['id'] or not codec['name'] or not codec['clockrate']:
                # ignore invalid payload-types
                continue
            farstream_codec: Farstream.Codec = Farstream.Codec.new(
                int(codec['id']),
                codec['name'],
                self.farstream_media,
                int(codec['clockrate']))
            if 'channels' in codec:
                farstream_codec.channels = int(codec['channels'])
            for param in codec.iterTags('parameter'):
                farstream_codec.add_optional_parameter(
                    param['name'], str(param['value']))
            for i in feedback_params:
                farstream_codec.add_feedback_parameter(
                    i.get_fs_type(), i.get_fs_type(), i.get_fs_extra_params()
                )
            for param in codec.iterTags('rtcp-fb'):
                i = RtcpFeedbackItem.from_node(param)
                farstream_codec.add_feedback_parameter(
                    i.get_fs_type(), i.get_fs_type(), i.get_fs_extra_params()
                )
            for param in codec.iterTags('rtcp-fb-trr-int'):
                farstream_codec.minimum_reporting_interval = \
                    int(param.attrs['value'])
            codecs.append(farstream_codec)
        for codec in codecs:
            print(f"XXX: got codec (farstream): {dump_codec(codec)}")
        if codecs:
            try:
                self.p2pstream.set_remote_codecs(codecs)
            except GLib.Error:
                raise FailedApplication
        self.update_rtcp_mux()

    def iter_codecs(self) -> Iterator[nbxmpp.Node]:
        print(f"XXX: content({id(self):#x}).iter_codecs()")
        codecs: list[Farstream.Codec] = self.p2psession.props.codecs_without_config
        for codec in codecs:
            print(f'XXX: own codec: {dump_codec(codec)}')
            attrs = {
                'name': codec.encoding_name,
                'id': codec.id,
            }
            if codec.channels > 0:
                attrs['channels'] = codec.channels
            if codec.clock_rate:
                attrs['clockrate'] = codec.clock_rate
            payload = []
            if codec.optional_params:
                payload += [nbxmpp.Node('parameter',
                                        {'name': p.name, 'value': p.value})
                            for p in codec.optional_params]
            if codec.feedback_params:
                payload += [
                    RtcpFeedbackItem.from_farstream(param).get_node()
                    for param
                    in codec.feedback_params
                ]
            if codec.minimum_reporting_interval != GLib.MAXUINT:
                node = nbxmpp.Node('rtcp-fb-trr-int',
                                   { 'value': str(codec.minimum_reporting_interval) })
                node.setNamespace(NAMESPACE_RTCP_FB)
                payload.append(node)

            yield nbxmpp.Node('payload-type', attrs, payload)

    def __stop(self, *args: Any) -> None:
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)

    def __del__(self) -> None:
        self.__stop()

    def destroy(self) -> None:
        JingleContent.destroy(self)
        if self.p2psession and self.dtls_ready():
            self.p2psession.disconnect_by_func(self._on_peer_pem)
        if self.p2pstream:
            self.p2pstream.disconnect_by_func(self._on_src_pad_added)
        if self.pipeline:
            self.pipeline.get_bus().disconnect_by_func(self._on_gst_message)


class JingleAudio(JingleRTPContent):
    '''
    Jingle VoIP sessions consist of audio content transported over an ICE UDP
    protocol
    '''

    def __init__(self,
                 session: JingleSession,
                 transport: JingleTransport | None = None,
                 options: JingleRTPOptions | None = None,
                 ) -> None:
        JingleRTPContent.__init__(self, session, 'audio', transport, options)

    def set_mic_volume(self, vol: float) -> None:
        '''
        vol must be between 0 and 1
        '''
        self.mic_volume.set_property('volume', vol)

    def set_out_volume(self, vol: float) -> None:
        '''
        vol must be between 0 and 1
        '''
        self.out_volume.set_property('volume', vol)

    def setup_stream(self) -> None:
        JingleRTPContent._setup_stream(self, self._on_src_pad_added)

        # list of codecs that are explicitly allowed
        allow_codecs: list[Farstream.Codec] = [
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'OPUS',
                                Farstream.MediaType.AUDIO, 48000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'SPEEX',
                                Farstream.MediaType.AUDIO, 32000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'G722',
                                Farstream.MediaType.AUDIO, 8000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'SPEEX',
                                Farstream.MediaType.AUDIO, 16000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'PCMA',
                                Farstream.MediaType.AUDIO, 8000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'PCMU',
                                Farstream.MediaType.AUDIO, 8000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'SPEEX',
                                Farstream.MediaType.AUDIO, 8000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'AMR',
                                Farstream.MediaType.AUDIO, 8000),
        ]

        # disable all other codecs
        disable_codecs: list[Farstream.Codec] = []
        codecs_without_config = self.p2psession.props.codecs_without_config
        allowed_encoding_names = [c.encoding_name for c in allow_codecs]
        allowed_encoding_names.append('telephone-event')
        for codec in allow_codecs:
            print(f"XXX: allowed codec: {dump_codec(codec)}")
        for codec in codecs_without_config:
            if codec.encoding_name not in allowed_encoding_names:
                disable_codecs.append(Farstream.Codec.new(
                    Farstream.CODEC_ID_DISABLE,
                    codec.encoding_name,
                    Farstream.MediaType.AUDIO,
                    codec.clock_rate))
                print(f"XXX: disallowed codec: {dump_codec(disable_codecs[-1])}")

        self.p2psession.set_codec_preferences(allow_codecs + disable_codecs)

        self._setup_src(self.get_src())
        self._setup_sink(self.get_sink())

        # The following is needed for farstream to process ICE requests:
        self.pipeline.set_state(Gst.State.PLAYING)

        self._dump_pipeline('audio')

    def _setup_src(self, src: Gst.Bin):
        self.mic_volume = src.get_by_name('gajim_vol')
        JingleRTPContent._setup_src(self, src)

    def _remove_src(self):
        self.mic_volume = None
        JingleRTPContent._remove_src(self)

    def _setup_sink(self, sink: Gst.Bin):
        self.out_volume = sink.get_by_name('gajim_out_vol')
        JingleRTPContent._setup_sink(self, sink)

    def _remove_sink(self):
        self.out_volume = None
        JingleRTPContent._remove_sink(self)

    def get_src(self) -> Gst.Bin | None:
        # TODO: Add queues?
        if 'webrtcdsp' in self.available_gst_plugins:
            return self.make_bin_from_config(
                'audio_input_device',
                '''
                %s
                ! audioconvert
                ! audioresample
                ! audio/x-raw,rate=48000
                ! webrtcdsp
                    echo-suppression-level=high
                    noise-suppression-level=very-high
                    voice-detection=true
                ''',
                _('audio input'))
        else:
            return self.make_bin_from_config(
                'audio_input_device',
                '''
                %s
                ! audioconvert
                ''',
                _('audio input'))

    def get_sink(self) -> Gst.Bin | None:
        # TODO: Add queues?
        # setting name=webrtcechoprobe0 is needed because lingering probes
        # cause a bug in subsequent calls
        if 'webrtcdsp' in self.available_gst_plugins:
            return self.make_bin_from_config(
                'audio_output_device',
                '''
                audioconvert
                ! audioresample
                ! audio/x-raw,rate=48000
                ! volume name=gajim_out_vol
                ! webrtcechoprobe name=webrtcechoprobe0
                ! %s
                ''',
                _('audio output'))
        else:
            return self.make_bin_from_config(
                'audio_output_device',
                '''
                audioconvert
                ! volume name=gajim_out_vol
                ! %s
                ''',
                _('audio output'))

    def get_fallback_src(self) -> Gst.Element | None:
        return Gst.parse_bin_from_description(
            '''
            audiotestsrc is-live=true
            ! audio/x-raw,rate=8000
            ! audioconvert
            ''',
            ghost_unlinked_pads=True,
        )


class JingleVideo(JingleRTPContent):

    def __init__(self,
                 session: JingleSession,
                 transport: JingleTransport | None = None,
                 options: JingleRTPOptions | None = None,
                 ) -> None:
        JingleRTPContent.__init__(self, session, 'video', transport, options)

    def setup_stream(self) -> None:
        # TODO: Everything is not working properly:
        # sometimes, one window won't show up,
        # sometimes it'll freeze...
        JingleRTPContent._setup_stream(self, self._on_src_pad_added)
        bus = self.pipeline.get_bus()
        bus.enable_sync_message_emission()

        # list of codecs that are explicitly allowed
        # for now only VP8/H264 (available in gst-plugins-good)
        allow_codecs: list[Farstream.Codec] = [
            # Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'VP9',
            #                     Farstream.MediaType.VIDEO, 90000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'VP8',
                                Farstream.MediaType.VIDEO, 90000),
            Farstream.Codec.new(Farstream.CODEC_ID_ANY, 'H264',
                                Farstream.MediaType.VIDEO, 90000),
        ]

        # disable all other codecs
        disable_codecs: list[Farstream.Codec] = []
        codecs_without_config = self.p2psession.props.codecs_without_config
        allowed_encoding_names = [c.encoding_name for c in allow_codecs]
        for codec in codecs_without_config:
            if codec.encoding_name not in allowed_encoding_names:
                disable_codecs.append(Farstream.Codec.new(
                    Farstream.CODEC_ID_DISABLE,
                    codec.encoding_name,
                    Farstream.MediaType.VIDEO,
                    codec.clock_rate))

        self.p2psession.set_codec_preferences(allow_codecs + disable_codecs)

    def do_setup(self,
                 self_display_sink: Gst.Element,
                 other_sink: Gst.Element
                 ) -> None:
        if app.settings.get('video_see_self'):
            tee = ('! tee name=split ! queue name=self-display-queue split. ! '
                   'queue name=network-queue')
        else:
            tee = ''

        self.sink = other_sink
        self.pipeline.add(self.sink)

        self.src_bin = self.make_bin_from_config(
            'video_input_device',
            '%%s %s' % tee,
            _('video input'))

        self.pipeline.add(self.src_bin)
        if app.settings.get('video_see_self'):
            self.pipeline.add(self_display_sink)
            self_display_queue = self.src_bin.get_by_name('self-display-queue')
            self_display_queue.get_static_pad('src').link_maybe_ghosting(
                self_display_sink.get_static_pad('sink'))

        self.src_bin.get_static_pad('src').link(
            self.p2psession.get_property('sink-pad'))

        # The following is needed for farstream to process ICE requests:
        self.pipeline.set_state(Gst.State.PLAYING)

        self._dump_pipeline('video')

    def get_fallback_src(self) -> Gst.Element | None:
        # TODO: Use avatar?
        return Gst.parse_bin_from_description(
            '''
            videotestsrc is-live=true
            ! video/x-raw,framerate=10/1
            ! videoconvert
            ''',
            True,
        )


def get_content(desc: nbxmpp.Node) -> type[JingleContent]:
    return {
        'audio': JingleAudio,
        'video': JingleVideo,
    }.get(desc['media'])


contents[Namespace.JINGLE_RTP] = get_content
