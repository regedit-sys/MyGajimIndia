import logging
import uuid

import nbxmpp

from gajim.common.jingle_bells.content_holder import ContentHolder
from gajim.common.jingle_session import JingleStates

from ..events import CallStarted
from ..events import CallStopped
from ..events import CallUpdated
from ..events import IncomingCall
from ..events import CallInfo
from . import adhoc_async
from . import xmpp_sdp
from .codec_util import filter_codecs


log = logging.getLogger("app.c.jingle_session")


def jingle_session_terminate(sid):
    j = nbxmpp.Node(
        "urn:xmpp:jingle:1 jingle", {"action": "session-terminate", "sid": sid}
    )
    j.addChild("reason").addChild("busy")
    return j


def find_jmi_kid(stanza):
    return tuple(
        filter(
            lambda kid: kid.namespace == "urn:xmpp:jingle-message:0",
            stanza.kids,
        )
    )[0]


def jmi_proceed(peer_jid, sid):
    return nbxmpp.Message(
        to=peer_jid,
        payload=nbxmpp.Node("urn:xmpp:jingle-message:0 proceed", {"id": sid}),
    )


def jmi_reject_msg(to, sid, tag="busy", text="Busy"):
    stanza = nbxmpp.Message(to=to)
    reject_node = stanza.addChild(
        "urn:xmpp:jingle-message:0 reject", {"id": sid}
    )
    reason_node = stanza.addChild("urn:xmpp:jingle:1 jingle")
    reason_node.addChild(tag)
    reason_node.addChild("text", payload=[text])
    return stanza


def jmi_retract_msg(to, sid, text="Retracted"):
    stanza = nbxmpp.Message(to=to)
    retract_node = stanza.addChild(
        "urn:xmpp:jingle-message:0 retract", {"id": sid}
    )
    reason = retract_node.addChild("urn:xmpp:jingle:1 reason")
    reason.addChild("cancel")
    reason.addChild("text", payload=[text])
    return stanza


def jmi_propose_msg(to, sid, content_types):
    stanza = nbxmpp.Message(to=to)
    propose_node = stanza.addChild("urn:xmpp:jingle-message:0 propose")
    propose_node["id"] = sid
    for content_type in content_types:
        propose_node.addChild(
            "urn:xmpp:jingle:apps:rtp:1 description",
            {"media": content_type},
        )
    return stanza


class JingleAVSession:
    """
    Incoming:
    # Somewhere inside the jingle module
    sid = get_sid_from_jmi_or_iq(stanza)
    jingle_session=JingleSession(sid)
    jingle_session.start_incoming()
    jingle_session.on_stanza(...)

    # From the user interface:
    jingle_session.accept()
    jingle_session.terminate()

    Outgoing:
    jingle_session=JingleSession()
    jingle_session.start_call('user@host.im/optional_resource', ['audio', 'video'])
    jingle_session.terminate()

    """
    def __init__(
        self,
        stream_factory,
        sid=None,
    ):

        self.sid = sid or str(uuid.uuid1())

        # We set this when the user accepts the session
        self._accept_f = adhoc_async.MyFuture()

        self._host_task = None
        self.content_holder = ContentHolder()
        self.state = JingleStates.ACTIVE

        self.stream = stream_factory(self)
        self.iq_ids = {}
        self.we_cancelled = True
        self._iq_futures = {}
        self.peer_jid = None
        self.content_types = None
        self.on_stanza = self.stream.on_stanza  # dummy for Jingle
        self.forever = adhoc_async.MyFuture()
        # We only want CallStopped to be called once.
        self.__terminate_called = False
        self._self_video_task = None
        self._process_stanzas_running = False
        # We want to accumulate incoming transport-info's, but also have to wait for PeerConnections to be ready before
        # we can pass them through
        self._incoming_tr_info_q = adhoc_async.Queue()

    @property
    def account(self):
        return self.stream.gajim_client.account

    @property
    def accepted(self):
        return self._accept_f.is_set

    def collect_iq_id(self, *args):
        # dummy to not mess with Jingle module too much
        pass

    def start_outgoing(self, jid, content_types=("audio",)):
        """
        Calls jid. If the jid is bare uses jmi, if a resource is specified,
        sends session-initiate to that resource straight away.
        """
        self.jid = nbxmpp.JID.from_string(jid)
        self._host_task = adhoc_async.MyTask(
            self.outgoing_coro(jid, content_types)
        )

    def start_incoming(self):
        self._host_task = adhoc_async.MyTask(self.incoming_coro())

    async def run(self):
        self.stream.raise_event(CallInfo, 'Call ongoing')
        """
        We use the nursery idea to make sure any of the following failing leads to everything else being cancelled:
        - xmpp session signalling
        - rtp stream
        - gstreamer streams
        Once any single coroutine being run within this session errors out,
        all others are cancelled automatically, how neat is that?
        """
        async with adhoc_async.MyNursery() as n:
            n.start_soon(self.content_holder.play())
            n.start_soon(self.send_local_candidates())
            n.start_soon(self._process_incoming_tr_info_q())
            n.start_soon(self._process_stanzas())
            n.start_soon(self.notify_contents())

    async def notify_contents(self):
        pass

    async def _process_incoming_tr_info_q(self):
        while 1:
            iq = await self._incoming_tr_info_q.get()
            jingle = iq.getTag("jingle")

            await self.content_holder.add_remote_candidate(
                xmpp_sdp.candidate_jingle_to_sdp(
                    jingle.getTag("content")
                    .getTag("transport")
                    .getTag("candidate")
                ),
                mid=jingle.getTag("content")["name"],
            )
            self.stream.ack(iq)

    async def _process_stanzas(self):
        if self._process_stanzas_running:
            return
        self._process_stanzas_running = 1

        try:
            while 1:
                iq = await self.stream.read_stanza()
                jingle = iq.getTag("jingle")
                if jingle["action"] == "transport-info":
                    self._incoming_tr_info_q.put_nowait(iq)
                elif jingle["action"] == "session-terminate":
                    self.terminate("peer")
                    return
                    
        except adhoc_async.CancelledError:
            raise

    def terminate(self, by="us"):
        if self.__terminate_called:
            return
        self.__terminate_called = True
        self.we_cancelled = True
        if by:
            self.stream.raise_event(CallStopped, by)
        self._host_task.cancel()

    async def send_local_candidates(self):
        while 1:
            cand, media = await self.content_holder.local_candidate_queue.get()
            tr_info = xmpp_sdp.candidate_sdp_to_jingle_transport_info(
                self.sid,
                cand,
                self.content_holder.contents[
                    media
                ].pc.local_description.replace("\r\n", "\n"),
            )
            self.stream.send_iq(tr_info)

    async def _direct_outgoing(self):
        """
        Sends session-initiate and takes it from there.
        Can be called after JMI negotiation or on its own. The session can
        already be accepted or not.
        """
        try:
            self.stream.send_iq(
                xmpp_sdp.split_sdp_to_jingle(
                    await self.content_holder.initiate(self.content_types),
                    "session-initiate",
                    self.sid,
                )
            )
            their_session_accept = await self.stream.read_stanza()
            self.stream.ack(their_session_accept)

            if (
                their_session_accept.getTag("jingle")["action"]
                == "session-terminate"
            ):
                self.terminate(by="peer")
                # FIXME: self.terminate() should be enough?
                raise adhoc_async.CancelledError
            self.stream.raise_event(CallInfo, 'Peer accepted jingle session')
            self.content_holder.on_session_accept(
                xmpp_sdp.jingle_to_split_sdp(
                    their_session_accept.getTag("jingle")
                )
            )
            await self.run()

        except adhoc_async.CancelledError:
            self.stream.send_iq(jingle_session_terminate(self.sid))
            raise

    async def outgoing_coro(self, jid, content_types=("audio",)):
        self.stream.raise_event(CallInfo, 'Discovering ICE servers')
        if not isinstance(jid, nbxmpp.JID):
            jid = nbxmpp.JID.from_string(jid)
        self.peer_jid = jid
        try:

            self.content_holder.ice_servers = (
                await self.stream.get_ice_servers()
            )

            self.content_holder.add_contents_from_types(content_types)
            self.stream.raise_event(CallStarted)
            for c in self.content_holder.contents.values():
                self.stream.raise_event(CallUpdated, c)
            self.content_types = content_types
            if not self.peer_jid.resource:
                self.stream.raise_event(CallInfo, 'Calling')
                self.stream.send_stanza(
                    jmi_propose_msg(self.peer_jid, self.sid, content_types)
                )

                while 1:
                    jmi_stanza = await self.stream.read_stanza()
                    kid = find_jmi_kid(jmi_stanza)
                    if kid.name == "proceed":
                        self.stream.raise_event(CallInfo, 'Accepting')
                        self.peer_jid = jmi_stanza["from"]
                        break
                    if kid.name == "reject":
                        self.terminate()
                        return

        except adhoc_async.CancelledError:
            # User stops us
            self.stream.send_stanza(jmi_retract_msg(self.peer_jid, self.sid))
            self.terminate()
            raise

        await self._direct_outgoing()

    def make_iq(self, payload):
        iq = nbxmpp.Iq(typ="set", to=self.peer_jid)
        iq.addChild(node=payload)
        return iq

    async def _direct_incoming(self, stanza):
        """
        Call when we have already got sesion-initiate, be that after jmi or
        straight away
        """
        self.stream.ack(stanza)
        async with adhoc_async.MyNursery() as n:
            try:
                if (stanza.name, stanza.getTag("jingle")["action"]) != (
                    "iq",
                    "session-initiate",
                ):
                    self.stream.send_iq(jingle_session_terminate(self.sid))
                    self.terminate("peer")
                    return
                iq_content_types = [
                    c.getTag("description")["media"]
                    for c in stanza.getTag("jingle").iterTags("content")
                ]
                if self.content_types and set(self.content_types) != set(
                    self.content_types
                ):
                    raise ValueError(
                        f"Looks like the peer is trying to trick us: we agreed to {self.content_types} but now"
                        f"are getting {iq_content_types}"
                    )
                else:
                    self.content_types = iq_content_types
                self.peer_jid = stanza["from"]
                n.start_soon(self._process_stanzas())
                if not self._accept_f.is_set:
                    # We're not yet accepted = there was no jmi, the user hasn't
                    # been notified of the incoming call. Tell him now and
                    # wait to be accepted
                    self.stream.raise_event(IncomingCall)
                    await self._accept_f
                    self.stream.raise_event(CallStarted)
                self.content_holder.ice_servers = (
                    await self.stream.get_ice_servers()
                )

                self.stream.send_iq(
                    xmpp_sdp.split_sdp_to_jingle(
                        await self.content_holder.accept(
                            xmpp_sdp.jingle_to_split_sdp(
                                filter_codecs(stanza.getTag("jingle"))
                            )
                        ),
                        "session-accept",
                        self.sid,
                    )
                )
                for c in self.content_holder.contents.values():
                    self.stream.raise_event(CallUpdated, c)

                await self.run()
            except adhoc_async.CancelledError:
                # with the current adhoc_async implementation I cannot await inside
                # a cancellation handler - but do we really care what the peer replies to our
                # session-terminate?
                self.stream.send_iq(jingle_session_terminate(self.sid))
                raise

    async def incoming_coro(self):
        try:
            stanza = await self.stream.read_stanza()

            if stanza.name == "message":
                jmi_kid = find_jmi_kid(stanza)
                if jmi_kid.name != "propose":
                    # the jmi msg we received wasn't <propose> - just ignore?
                    self.terminate("")
                    raise adhoc_async.CancelledError
                # Go ahead create session from <propose>
                self.peer_jid = stanza["from"]
                self.content_types = [
                    desc["media"] for desc in jmi_kid.iterTags("description")
                ]

                self.stream.raise_event(IncomingCall)
                try:
                    # before the user accepts we can get <accept/>, which means
                    # our other device answered the phone, so this session ends.
                    # otherwise, wait for the user to call self.accept()
                    while 1:
                        async with adhoc_async.MyNursery() as n:
                            t = n.start_soon(self.stream.read_stanza())
                            await adhoc_async.wait(
                                [self._accept_f, t], adhoc_async.FIRST_COMPLETED
                            )
                            if self._accept_f.is_set:
                                self.stream.raise_event(CallStarted)
                                t.cancel()
                                break
                            else:
                                jmi_kid = find_jmi_kid(t.val)
                                if jmi_kid.name == "accept":

                                    self.terminate("peer")
                                    return
                                elif jmi_kid.name == "retract":
                                    self.terminate("peer")
                                    return

                except adhoc_async.CancelledError:
                    # reject at the jmi stage
                    self.stream.send_stanza(
                        jmi_reject_msg(self.peer_jid, self.sid)
                    )
                    raise

                self.stream.send_stanza(jmi_proceed(self.peer_jid, self.sid))

                # we sent proceed - now we're to get session-initiate
                # sessint = await self.stream.read_stanza()
                # if sessint.name=='message'
                # got session-initiate
                while 1:
                    msg = await self.stream.read_stanza()
                    if msg.name == "message":
                        pass
                    else:
                        sessint = msg
                        break
                await self._direct_incoming(sessint)

            elif stanza.name == "iq":
                await self._direct_incoming(stanza)
        except adhoc_async.CancelledError:
            raise
        return

    def accept(self):
        self._accept_f.set_result(True)

    @property
    def mic_volume(self):
        return (
            self.content_holder.find_content_by_media_type("audio")
            .outgoing.pipe.get_by_name("mysrc")
            .props.volume
        )

    @mic_volume.setter
    def mic_volume(self, value):
        self.content_holder.find_content_by_media_type(
            "audio"
        ).outgoing.pipe.get_by_name("mysrc").props.volume = value

    def start_self_video(self):
        self._self_video_task = adhoc_async.MyTask(
            self.content_holder.find_content_by_media_type(
                "video"
            ).outgoing.play_self_video()
        )

    def stop_self_video(self):
        self._self_video_task and self._self_video_task.cancel()

    def get_self_widget(self):
        return self.content_holder.find_content_by_media_type(
            "video"
        ).outgoing.get_self_widget()

