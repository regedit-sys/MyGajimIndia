import os
import gc
import unittest
import weakref
from unittest import skipUnless
from unittest.mock import MagicMock

from nbxmpp.simplexml import XML2Node
from gi.repository import Gtk, Gst
from gajim.common.events import (
    IncomingCall,
    CallStopped,
    CallStarted,
    CallUpdated,
)
from gajim.common.jingle_bells import adhoc_async
from gajim.common.jingle_bells.adhoc_async import tick, nap
from gajim.common.jingle_bells.jingle_av_session import (
    JingleAVSession,
    find_jmi_kid,
)
from gajim.common.jingle_bells.codec_util import filter_codecs
from gajim.common.jingle_bells.content_holder import Content
from test.common.jingle_bells.helper import AdhocAsyncTestCase, mock_app_settings_get, create_test_session_pair

Gst.init([])

class MockBridge:
    def __init__(self):
        self.make_iq = unittest.mock.MagicMock()
        self.mock_incoming_stanzas = adhoc_async.Queue()
        self.mock_outgoing = adhoc_async.Queue()
        self.on_stanza = unittest.mock.MagicMock()
        self.raise_event = unittest.mock.MagicMock()
        self.get_ice_servers = unittest.mock.AsyncMock()
        
    def ack(self, iq):
        pass

    def send_stanza(self, stanza):
        assert not isinstance(stanza, unittest.mock.MagicMock)
        self.mock_outgoing.put_nowait(stanza)

    def send_iq(self, stanza):
        self.mock_outgoing.put_nowait(stanza)

    async def read_stanza(self):
        return await self.mock_incoming_stanzas.get()


class MockContentHolder:
    async def initiate(self, *args):
        return [_SDP_SAMPLES["audio"]]

    async def accept(self, *args):
        return [_SDP_SAMPLES["audio"]]

    async def play(self, *args):
        pass

    def add_contents_from_types(self, *args):
        pass

    def __init__(self, *args):
        self.contents = {}
        self.local_candidate_queue = adhoc_async.Queue()


class MockSessionTest(AdhocAsyncTestCase):
    def setUp(
        self,
    ):
        self._content_holder_patcher = unittest.mock.patch(
            "gajim.common.jingle_bells.jingle_av_session.ContentHolder",
            new_callable=lambda: MockContentHolder,
        )
        self._content_holder_patcher.start()
        self.addCleanup(self._content_holder_patcher.stop)
        self.bridge = MockBridge()
        self.gui = MagicMock()
        self.session = JingleAVSession(
            lambda x: self.bridge, lambda x: self.gui
        )

    async def assert_freed(self):
        wr = weakref.ref(self.session)
        await tick()
        del self.session
        del self.bridge
        gc.collect()
        self.assertIsNone(wr())

    async def test_bad_in_jmi(self):
        """
        Arbitrary jmi comes in, ignore
        """
        self.session.start_incoming()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
            <message from='juliet@capulet.example/phone'
             to='romeo@montague.example'
             type='chat'>
              <reject xmlns='urn:xmpp:jingle-message:0' id='ca3cf894-5325-482f-a412-a6e9f832298d'>
                <reason xmlns="urn:xmpp:jingle:1">
                  <busy/>
                  <text>Busy</text>
                </reason>
              </reject>
              <store xmlns="urn:xmpp:hints"/>
            </message>
            """
            )
        )
        self.assert_events([], "No events must be raised")

    async def test_out_jmi_reject(self, *args):
        """<propose/> - <reject/>
        This session sends jmi proposal and gets rejected straight away
        """
        self.session.start_outgoing("juliet@capulet.li")
        await tick()
        propose = await self.bridge.mock_outgoing.get()
        self.assertEqual(propose.name, "message")
        self.assertEqual(find_jmi_kid(propose).name, "propose")

        # this results in CallStopped
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <message from='juliet@capulet.example/phone'
                 to='romeo@montague.example'
                 type='chat'>
                  <reject xmlns='urn:xmpp:jingle-message:0' id='ca3cf894-5325-482f-a412-a6e9f832298d'>
                    <reason xmlns="urn:xmpp:jingle:1">
                      <busy/>
                      <text>Busy</text>
                    </reason>
                  </reject>
                  <store xmlns="urn:xmpp:hints"/>
                </message>
                """
            )
        )
        await tick()
        self.assert_events([CallStarted, CallStopped])
        await self.assert_freed()

    async def test_out_jmi_proceed_and_terminate(self, *args):
        """We offer and get <proceed>, but then we want to cancel and it's already
        jingle, not jmi cancellation"""
        self.session.start_outgoing("juliet@capulet.li")
        propose = await self.bridge.mock_outgoing.get()
        self.assertEqual(propose.name, "message")

        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
            <message from='juliet@capulet.example/phone'
                     to='romeo@montague.example'
                     type='chat'>
              <proceed xmlns='urn:xmpp:jingle-message:0' id='ca3cf894-5325-482f-a412-a6e9f832298d'/>
              <store xmlns="urn:xmpp:hints"/>
            </message>
            """
            )
        )
        sessint_jingle_node = await self.bridge.mock_outgoing.get()
        self.assertEqual(sessint_jingle_node["action"], "session-initiate")
        self.session.terminate()
        sessterm_jingle_node = await self.bridge.mock_outgoing.get()
        self.assertEqual(sessterm_jingle_node["action"], "session-terminate")
        self.assert_events([CallStarted, CallStopped])
        await self.assert_freed()

    async def test_out_jmi_retract(self, *args):
        """We propose and retract at the jmi stage"""
        self.session.start_outgoing("juliet@capulet.li")
        propose = await self.bridge.mock_outgoing.get()
        self.assertEqual(propose.name, "message")

        self.session.terminate()
        retract_jmi = await self.bridge.mock_outgoing.get()
        self.assertEqual(find_jmi_kid(retract_jmi).name, "retract")
        self.assert_events([CallStarted, CallStopped])
        await self.assert_freed()

    async def _test_in_jmi(self, *args):
        """We reject incoming jmi"""

        self.session.start_incoming()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
            <message from='romeo@montague.example/orchard'
                     to='juliet@capulet.example'
                     type='chat'>
              <propose xmlns='urn:xmpp:jingle-message:0' id='ca3cf894-5325-482f-a412-a6e9f832298d'>
                <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='audio'/>
              </propose>
              <store xmlns="urn:xmpp:hints"/>
            </message>
            """
            )
        )
        await tick()

    async def test_in_jmi_we_reject(self, *args):
        """in <propose/> - out <reject/>"""
        await self._test_in_jmi()
        self.session.terminate()
        reject = await self.bridge.mock_outgoing.get()
        self.assertEqual(reject.name, "message")
        self.assertEqual(find_jmi_kid(reject).name, "reject")
        await self.assert_freed()

    async def test_in_jmi_my_other_device_picks_up(self, *args):
        """in <propose/>, then my other device picks up"""
        await self._test_in_jmi()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <message xmlns="jabber:client" xml:lang="en" from="myself@draugr.de" type="chat" id="123">
                  <accept xmlns="urn:xmpp:jingle-message:0" id="IiS9ShFO54YMlkKe2FRDWA"/>
                </message>
                """
            )
        )
        await tick()
        await tick()
        self.assert_events([IncomingCall, CallStopped])
        await self.assert_freed()

    async def test_in_jmi_peer_retracts(self, *args):
        """ in <propose/> - in <retract/>"""
        await self._test_in_jmi()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
            <message from='romeo@montague.example/orchard'
                     to='juliet@capulet.example'
                     type='chat'>
              <retract xmlns='urn:xmpp:jingle-message:0' id='ca3cf894-5325-482f-a412-a6e9f832298d'>
                <reason xmlns="urn:xmpp:jingle:1">
                  <cancel/>
                  <text>Retracted</text>
                </reason>
              </retract>
              <store xmlns="urn:xmpp:hints"/>
            </message>
            """
            )
        )
        await tick()
        await tick()
        self.assert_events([IncomingCall, CallStopped])
        await self.assert_freed()

    async def _test_in_jmi_accept(self, *args):
        """Incoming session terminated by us after being accepted by us"""
        self.session.sid = "2134"  # this would be done from the Jingle module
        self.session.start_incoming()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <message from='romeo@montague.example/orchard'
                         to='juliet@capulet.example'
                         type='chat'>
                  <propose xmlns='urn:xmpp:jingle-message:0' id='2134'>
                    <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='audio'/>
                  </propose>
                  <store xmlns="urn:xmpp:hints"/>
                </message>
                """
            )
        )
        await tick()
        self.session.accept()
        proceed = await self.bridge.mock_outgoing.get()
        self.assertEqual(proceed.name, "message")
        self.assertEqual(find_jmi_kid(proceed).name, "proceed")

        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <iq from='romeo@montague.example/orchard'
                    id='ih28sx61'
                    to='juliet@capulet.example/phone'
                    type='set'>
                  <jingle xmlns='urn:xmpp:jingle:1'
                          action='session-initiate'
                          initiator='romeo@montague.example/orchard'
                          sid='ca3cf894-5325-482f-a412-a6e9f832298d'>
                    <content creator='initiator' name='voice'>
                      <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='audio'>
                        <payload-type id='96' name='speex' clockrate='16000'/>
                        <payload-type id='98' name='x-ISAC' clockrate='8000'/>
                      </description>
                      <transport xmlns='urn:xmpp:jingle:transports:ice-udp:1'
                                 pwd='asd88fgpdd777uzjYhagZg'
                                 ufrag='8hhy'>
                      </transport>
                    </content>
                  </jingle>
                </iq>
                """
            )
        )

        sessacc = await self.bridge.mock_outgoing.get()
        self.assertEqual(sessacc.name, "jingle")

    async def test_in_jmi_accept_terminate_by_us(self, *args):
        """We're in jingle stage, we terminate"""
        await self._test_in_jmi_accept()
        self.session.terminate()
        sessterm = await self.bridge.mock_outgoing.get()
        self.assertEqual(sessterm["action"], "session-terminate")
        await tick()
        self.assert_events([IncomingCall, CallStarted, CallStopped])
        self.assertEqual(self.bridge.raise_event.mock_calls[-1].args[1], "us")
        await self.assert_freed()

    async def test_in_jmi_accept_terminate_by_peer(self, *args):
        """We're in jingle stage, peer terminates"""
        await self._test_in_jmi_accept()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <iq type="set">
            <jingle xmlns="urn:xmpp:jingle:1" action="session-terminate" sid="2134">
              <reason>
                <busy />
              </reason>
            </jingle>
                </iq>
            """
            )
        )
        await tick()
        await tick()
        self.assert_events([IncomingCall, CallStarted, CallStopped])
        self.assertEqual(self.bridge.raise_event.mock_calls[-1].args[1], "peer")
        await self.assert_freed()

    async def _test_in_direct_jingle(self, *args):
        """Just sends incoming direct jingle request, no jmi"""
        self.session.sid = "2134"  # this would be done from the Jingle module
        self.session.start_incoming()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <iq from='romeo@montague.example/orchard'
                    id='ih28sx61'
                    to='juliet@capulet.example/phone'
                    type='set'>
                  <jingle xmlns='urn:xmpp:jingle:1'
                          action='session-initiate'
                          initiator='romeo@montague.example/orchard'
                          sid='ca3cf894-5325-482f-a412-a6e9f832298d'>
                    <content creator='initiator' name='voice'>
                      <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='audio'>
                        <payload-type id='96' name='speex' clockrate='16000'/>
                        <payload-type id='98' name='x-ISAC' clockrate='8000'/>
                      </description>
                      <transport xmlns='urn:xmpp:jingle:transports:ice-udp:1'
                                 pwd='asd88fgpdd777uzjYhagZg'
                                 ufrag='8hhy'>
                      </transport>
                    </content>
                  </jingle>
                </iq>
                """
            )
        )
        await tick()
        self.assert_events([IncomingCall])

    async def test_in_direct_jingle_accept_then_reject(self, *args):
        """Peer establishes session with directly, then rejects"""
        await self._test_in_direct_jingle()
        self.session.accept()
        jingle_node = await self.bridge.mock_outgoing.get()
        self.assertEqual(
            jingle_node["action"],
            "session-accept",
            "first we send session-initiate",
        )
        self.assert_events([IncomingCall, CallStarted])
        self.session.terminate()
        await tick()
        self.assert_events([IncomingCall, CallStarted, CallStopped])
        jingle_node = await self.bridge.mock_outgoing.get()
        self.assertEqual(
            jingle_node["action"],
            "session-terminate",
            "then we send session-terminate",
        )
        await self.assert_freed()

    async def test_in_direct_jingle_cancel(self, *args):
        """Peer sends session-initiate, then cancels before we accept"""
        await self._test_in_direct_jingle()
        self.bridge.mock_incoming_stanzas.put_nowait(
            XML2Node(
                """
                <iq xmlns="jabber:client" xml:lang="en" to="pusswuss@draugr.de/gajim.QNABPYOE" from="kurisumakise@draugr.de/Cheogram.7G7V" type="set" id="ziTILGTvdIzS">
                  <jingle xmlns="urn:xmpp:jingle:1" sid="D81vidsRvAA184ogvyHDrg" action="session-terminate">
                    <reason>
                      <cancel />
                </reason>
                </jingle>
                </iq>
                """
            )
        )

        await nap(100)
        self.assert_events([IncomingCall, CallStopped])
        await self.assert_freed()

    def assert_event_raised_once(self, ev):
        self.assertEqual(
            len(
                [
                    e
                    for e in self.bridge.raise_event.mock_calls
                    if e.args[0] == ev
                ]
            ),
            1,
        )

    def assert_events(self, evs, msg=None):
        self.assertSequenceEqual(
            [e.args[0] for e in self.bridge.raise_event.mock_calls if e.args[0].name!='call-info'], evs, msg
        )

@skipUnless(os.environ.get('TEST_SOUNDS',False), 'TEST_SOUNDS not set')
@unittest.mock.patch(
    "gajim.common.jingle_bells.content_holder.app.settings.get",
    side_effect=mock_app_settings_get,
)
class SessionTest(AdhocAsyncTestCase):
    def setUp(self):
        self.romeo_session, self.juliet_session = create_test_session_pair()
        self.romeo_session.name = "romeo"
        self.juliet_session.name = "juliet"

    async def ensure_freed(self):
        # Ensure both sessions have truly exited
        # If any coroutine is still running it'll retain a reference to the session
        self.juliet_weakref = weakref.ref(self.juliet_session)
        self.romeo_weakref = weakref.ref(self.romeo_session)
        del self.juliet_session
        del self.romeo_session
        await nap(100)
        gc.collect()
        self.assertIsNone(self.juliet_weakref(), "Juliet not dead")
        self.assertIsNone(self.romeo_weakref(), "Romeo not dead")

    async def test_reject_at_jmi_stage(self, _):
        """<propose/> - <reject/>
        Juliet rejects Romeo as soon as the poor fellow starts jmi.
        """
        self.juliet_session.start_incoming()
        self.romeo_session.start_outgoing("user@host.im")
        await tick()
        # Juliet rejects
        self.juliet_session.terminate()
        await tick()
        await nap(200)
        await self.ensure_freed()

    async def _establish_connection(self, content_types=("audio",)):
        """<jmi/>-<iq/>-SOUND-<iq sess-term>
        Romeo calls Juliet using jmi, she replies and only lets him beep for <2 seconds.
        """
        self.juliet_session.start_incoming()
        self.romeo_session.start_outgoing("user@host.im", content_types)
        await tick()
        self.juliet_session.accept()

    async def test_jmi_accept_and_reject(self, *args):
        await self._establish_connection()
        await nap(2000)  # sound
        self.juliet_session.terminate()
        await nap(200)
        await self.ensure_freed()

  
    def _verify_call_updates(self, who):
        for ev in who.stream.mock_raised_events:
            if isinstance(ev, CallUpdated):
                self.assertIsNotNone(ev.content)
                self.assertIsInstance(ev.content, Content)
                self.assertIsNotNone(ev.content.track.track_description)
                self.assertIn(ev.content.media, ("audio", "video"))
                break
        else:
            self.fail(f"CallUpdated not raised in {who}")

    @skipUnless(1, "")
    async def test_direct_accept_and_reject(self, _):
        """<iq/>-SOUND-<iq sess-term>
        Romeo calls Juliet with direct iq, she replies and only lets him beep for <2 seconds.
        """

        self.juliet_session.start_incoming()
        self.romeo_session.start_outgoing("user@host.im/resource")
        self.juliet_session.accept()
        await nap(2000)
        self.juliet_session.terminate()
        await self.ensure_freed()

    @unittest.skipUnless(1, "")
    async def test_direct_reject(self, _):
        """<iq sess-int>-<iq sess-term>
        Romeo calls Juliet with direct iq, Juliet rejects straight away.
        """
        self.juliet_session.start_incoming()
        self.romeo_session.start_outgoing("user@host.im/resource")
        await nap(300)
        self.juliet_session.terminate()
        await tick()
        await nap(300)
        self.assertIsInstance(
            self.romeo_session.stream.mock_raised_events[-1], CallStopped
        )
        await self.ensure_freed()


_SDP_SAMPLES = {
    "audio": """v=0
o=- 8770656990916039506 2 IN IP4 127.0.0.1
s=-
t=0 0
m=audio 9 UDP/TLS/RTP/SAVPF 0
c=IN IP4 0.0.0.0
a=mid:audio
a=ice-ufrag:vV4l
a=ice-pwd:Ikn/Dwv9e4oK0TXOVqw2Nm
a=ice-options:trickle
a=fingerprint:sha-256 CD:51:91:5A:8D:93:59:41:81:B9:70:5B:54:63:D7:DA:3D:B2:2D:53:8C:95:1A:98:E4:D3:EC:E3:DF:1C:AE:92
a=setup:active
a=candidate:1 1 udp 2015363327 192.168.100.4 34586 typ host generation 0
a=candidate:1 2 udp 2015363326 192.168.100.4 41693 typ host generation 0
a=candidate:3 1 udp 1679819007 188.169.140.131 34586 typ srflx raddr 192.168.100.4 rport 34586 generation 0
a=candidate:4 1 udp 505413887 136.243.32.116 49755 typ relay raddr 192.168.100.4 rport 34586 generation 0
a=candidate:3 2 udp 1679819006 188.169.140.131 41693 typ srflx raddr 192.168.100.4 rport 41693 generation 0
a=candidate:4 2 udp 505413886 136.243.32.116 49566 typ relay raddr 192.168.100.4 rport 41693 generation 0
a=rtpmap:0 PCMU/8000
a=sendrecv
a=rtcp-mux""",
    "video": """v=0
o=- 8770656990916039506 2 IN IP4 127.0.0.1
s=-
t=0 0
m=video 9 UDP/TLS/RTP/SAVPF 96
c=IN IP4 0.0.0.0
a=mid:video
a=ice-ufrag:Xd/S
a=ice-pwd:Su0eQdARVx89JJ6ph5c7AC
a=ice-options:trickle
a=fingerprint:sha-256 CD:51:91:5A:8D:93:59:41:81:B9:70:5B:54:63:D7:DA:3D:B2:2D:53:8C:95:1A:98:E4:D3:EC:E3:DF:1C:AE:92
a=setup:active
a=candidate:1 1 udp 2015363327 192.168.100.4 37206 typ host generation 0
a=candidate:1 2 udp 2015363326 192.168.100.4 55588 typ host generation 0
a=rtpmap:96 VP8/90000
a=sendrecv
a=rtcp-mux""",
}

sample_convers_sessint_audio_video = """
  <jingle xmlns="urn:xmpp:jingle:1" sid="s+Y4pS6vkQ7qd3msG9/BCQ" action="session-initiate">
    <group xmlns="urn:xmpp:jingle:apps:grouping:0" semantics="BUNDLE">
      <content name="0" />
      <content name="1" />
</group>
    <content name="0" creator="initiator">
      <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="video">
        <payload-type name="VP8" clockrate="90000" id="96">
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="goog-remb" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="transport-cc" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="fir" type="ccm" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="nack" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="pli" type="nack" />
</payload-type>
        <payload-type name="rtx" clockrate="90000" id="97">
          <parameter name="apt" value="96" />
</payload-type>
        <payload-type name="VP9" clockrate="90000" id="98">
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="goog-remb" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="transport-cc" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="fir" type="ccm" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="nack" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="pli" type="nack" />
</payload-type>
        <payload-type name="rtx" clockrate="90000" id="99">
          <parameter name="apt" value="98" />
</payload-type>
        <payload-type name="AV1" clockrate="90000" id="35">
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="goog-remb" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="transport-cc" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="fir" type="ccm" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="nack" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="pli" type="nack" />
</payload-type>
        <payload-type name="rtx" clockrate="90000" id="36">
          <parameter name="apt" value="35" />
</payload-type>
        <payload-type name="H264" clockrate="90000" id="127">
          <parameter name="level-asymmetry-allowed" value="1" />
          <parameter name="packetization-mode" value="1" />
          <parameter name="profile-level-id" value="42e01f" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="goog-remb" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="transport-cc" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="fir" type="ccm" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="nack" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" subtype="pli" type="nack" />
</payload-type>
        <payload-type name="rtx" clockrate="90000" id="124">
          <parameter name="apt" value="127" />
</payload-type>
        <payload-type name="red" clockrate="90000" id="123" />
        <payload-type name="rtx" clockrate="90000" id="122">
          <parameter name="apt" value="123" />
</payload-type>
        <payload-type name="ulpfec" clockrate="90000" id="125" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:toffset" id="1" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time" id="2" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:3gpp:video-orientation" id="3" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01" id="4" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/playout-delay" id="5" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/video-content-type" id="6" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/video-timing" id="7" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/color-space" id="8" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:sdes:mid" id="9" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id" id="10" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id" id="11" />
        <extmap-allow-mixed xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" />
        <ssrc-group xmlns="urn:xmpp:jingle:apps:rtp:ssma:0" semantics="FID">
          <source ssrc="470960368" />
          <source ssrc="3315654247" />
</ssrc-group>
        <source xmlns="urn:xmpp:jingle:apps:rtp:ssma:0" ssrc="470960368">
          <parameter name="cname" value="VP5K/Potp+Ps7U5I" />
          <parameter name="msid" value="- video-track-d87ebaf8-63c0-46df-afc8-9a3f8b85551d" />
</source>
        <source xmlns="urn:xmpp:jingle:apps:rtp:ssma:0" ssrc="3315654247">
          <parameter name="cname" value="VP5K/Potp+Ps7U5I" />
          <parameter name="msid" value="- video-track-d87ebaf8-63c0-46df-afc8-9a3f8b85551d" />
</source>
        <rtcp-mux />
</description>
      <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" pwd="ETethO6C7/QcL6GA8UoR70Ui" ufrag="ZPT7">
        <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" setup="actpass" hash="sha-256">8C:B3:93:17:2B:73:3B:7E:04:A9:43:F1:62:52:FA:E8:98:1F:49:E9:5C:77:25:86:3E:B1:79:AA:3B:79:D9:54</fingerprint>
</transport>
</content>
    <content name="1" creator="initiator">
      <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="audio">
        <payload-type channels="2" name="opus" clockrate="48000" id="111">
          <parameter name="minptime" value="10" />
          <parameter name="useinbandfec" value="1" />
          <rtcp-fb xmlns="urn:xmpp:jingle:apps:rtp:rtcp-fb:0" type="transport-cc" />
</payload-type>
        <payload-type channels="2" name="red" clockrate="48000" id="63" />
        <payload-type name="ISAC" clockrate="16000" id="103" />
        <payload-type name="ISAC" clockrate="32000" id="104" />
        <payload-type name="G722" clockrate="8000" id="9" />
        <payload-type name="ILBC" clockrate="8000" id="102" />
        <payload-type name="PCMU" clockrate="8000" id="0" />
        <payload-type name="PCMA" clockrate="8000" id="8" />
        <payload-type name="CN" clockrate="32000" id="106" />
        <payload-type name="CN" clockrate="16000" id="105" />
        <payload-type name="CN" clockrate="8000" id="13" />
        <payload-type name="telephone-event" clockrate="48000" id="110" />
        <payload-type name="telephone-event" clockrate="32000" id="112" />
        <payload-type name="telephone-event" clockrate="16000" id="113" />
        <payload-type name="telephone-event" clockrate="8000" id="126" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:ssrc-audio-level" id="14" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time" id="2" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01" id="4" />
        <rtp-hdrext xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" uri="urn:ietf:params:rtp-hdrext:sdes:mid" id="9" />
        <extmap-allow-mixed xmlns="urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" />
        <source xmlns="urn:xmpp:jingle:apps:rtp:ssma:0" ssrc="1373062456">
          <parameter name="cname" value="VP5K/Potp+Ps7U5I" />
          <parameter name="msid" value="- audio-track-b3dc3014-13ea-4632-bebd-1458ca5098d1" />
</source>
        <rtcp-mux />
</description>
      <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" pwd="ETethO6C7/QcL6GA8UoR70Ui" ufrag="ZPT7">
        <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" setup="actpass" hash="sha-256">8C:B3:93:17:2B:73:3B:7E:04:A9:43:F1:62:52:FA:E8:98:1F:49:E9:5C:77:25:86:3E:B1:79:AA:3B:79:D9:54</fingerprint>
</transport>
</content>
</jingle>
"""
