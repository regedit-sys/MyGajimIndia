import re
import unittest
from contextlib import suppress

import gi
import libdatachannel
from nbxmpp.simplexml import XML2Node
from parameterized import parameterized

from gajim.common.jingle_bells import xmpp_sdp

gi.require_version("GLib", "2.0")
from gi.repository import GLib

libdatachannel.threadsafe_scheduler = GLib.idle_add

dino_video_input = """
<jingle xmlns="urn:xmpp:jingle:1" action="session-initiate" sid="example-sid">
  <content creator="initiator" name="audio">
    <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="audio">
      <payload-type id="0" clockrate="8000" name="PCMU"/>
      <rtcp-mux/>
    </description>
    <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" ufrag="vV4l" pwd="Ikn/Dwv9e4oK0TXOVqw2Nm">
      <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" hash="sha-256" setup="active">CD:51:91:5A:8D:93:59:41:81:B9:70:5B:54:63:D7:DA:3D:B2:2D:53:8C:95:1A:98:E4:D3:EC:E3:DF:1C:AE:92</fingerprint>
      <candidate component="1" foundation="1" generation="0" id="81ebaed9" ip="192.168.100.4" network="0" port="34586" priority="2015363327" protocol="udp" type="host"/>
      <candidate component="2" foundation="1" generation="0" id="aa6c878e" ip="192.168.100.4" network="0" port="41693" priority="2015363326" protocol="udp" type="host"/>
      <candidate component="1" foundation="3" generation="0" id="c172acf1" ip="188.169.140.131" network="0" port="34586" priority="1679819007" protocol="udp" type="srflx" rel-addr="192.168.100.4" rel-port="34586"/>
      <candidate component="1" foundation="4" generation="0" id="d0e49383" ip="136.243.32.116" network="0" port="49755" priority="505413887" protocol="udp" type="relay" rel-addr="192.168.100.4" rel-port="34586"/>
      <candidate component="2" foundation="3" generation="0" id="e6185b00" ip="188.169.140.131" network="0" port="41693" priority="1679819006" protocol="udp" type="srflx" rel-addr="192.168.100.4" rel-port="41693"/>
      <candidate component="2" foundation="4" generation="0" id="cd0feecc" ip="136.243.32.116" network="0" port="49566" priority="505413886" protocol="udp" type="relay" rel-addr="192.168.100.4" rel-port="41693"/>
    </transport>
  </content>
  <content creator="initiator" name="video">
    <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="video">
      <payload-type id="96" clockrate="90000" name="VP8"/>
      <rtcp-mux/>
    </description>
    <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" ufrag="Xd/S" pwd="Su0eQdARVx89JJ6ph5c7AC">
      <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" hash="sha-256" setup="active">CD:51:91:5A:8D:93:59:41:81:B9:70:5B:54:63:D7:DA:3D:B2:2D:53:8C:95:1A:98:E4:D3:EC:E3:DF:1C:AE:92</fingerprint>
      <candidate component="1" foundation="1" generation="0" id="579faa8e" ip="192.168.100.4" network="0" port="37206" priority="2015363327" protocol="udp" type="host"/>
      <candidate component="2" foundation="1" generation="0" id="73f2ccfd" ip="192.168.100.4" network="0" port="55588" priority="2015363326" protocol="udp" type="host"/>
    </transport>
  </content>
</jingle>
"""

conversations_video_session_initiate_example = """
  <jingle xmlns='urn:xmpp:jingle:1' sid='example-sid' action='session-initiate'>
    <group xmlns='urn:xmpp:jingle:apps:grouping:0' semantics='BUNDLE'>
      <content name='0' />
      <content name='1' />
    </group>
    <content name='0' creator='initiator'>
      <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='video'>
        <payload-type name='VP8' clockrate='90000' id='96'>
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='goog-remb' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='transport-cc' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='fir' type='ccm' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='nack' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='pli' type='nack' />
        </payload-type>
        <payload-type name='rtx' clockrate='90000' id='97'>
          <parameter name='apt' value='96' />
        </payload-type>
        <payload-type name='VP9' clockrate='90000' id='98'>
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='goog-remb' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='transport-cc' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='fir' type='ccm' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='nack' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='pli' type='nack' />
        </payload-type>
        <payload-type name='rtx' clockrate='90000' id='99'>
          <parameter name='apt' value='98' />
        </payload-type>
        <payload-type name='AV1' clockrate='90000' id='35'>
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='goog-remb' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='transport-cc' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='fir' type='ccm' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='nack' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='pli' type='nack' />
        </payload-type>
        <payload-type name='rtx' clockrate='90000' id='36'>
          <parameter name='apt' value='35' />
        </payload-type>
        <payload-type name='H264' clockrate='90000' id='127'>
          <parameter name='level-asymmetry-allowed' value='1' />
          <parameter name='packetization-mode' value='1' />
          <parameter name='profile-level-id' value='42e01f' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='goog-remb' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='transport-cc' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='fir' type='ccm' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='nack' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' subtype='pli' type='nack' />
        </payload-type>
        <payload-type name='rtx' clockrate='90000' id='124'>
          <parameter name='apt' value='127' />
        </payload-type>
        <payload-type name='red' clockrate='90000' id='123' />
        <payload-type name='rtx' clockrate='90000' id='122'>
          <parameter name='apt' value='123' />
        </payload-type>
        <payload-type name='ulpfec' clockrate='90000' id='125' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:toffset' id='1' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time' id='2' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:3gpp:video-orientation' id='3' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01' id='4' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/playout-delay' id='5' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/video-content-type' id='6' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/video-timing' id='7' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/color-space' id='8' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:sdes:mid' id='9' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id' id='10' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id' id='11' />
        <extmap-allow-mixed xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' />
        <ssrc-group xmlns='urn:xmpp:jingle:apps:rtp:ssma:0' semantics='FID'>
          <source ssrc='2576403117' />
          <source ssrc='1393108721' />
        </ssrc-group>
        <source xmlns='urn:xmpp:jingle:apps:rtp:ssma:0' ssrc='2576403117'>
          <parameter name='cname' value='R+145ZnPlH/vYmXs' />
          <parameter name='msid' value='- video-track-ee82d28e-1892-49bb-af31-61fdc40fb491' />
        </source>
        <source xmlns='urn:xmpp:jingle:apps:rtp:ssma:0' ssrc='1393108721'>
          <parameter name='cname' value='R+145ZnPlH/vYmXs' />
          <parameter name='msid' value='- video-track-ee82d28e-1892-49bb-af31-61fdc40fb491' />
        </source>
        <rtcp-mux />
      </description>
      <transport xmlns='urn:xmpp:jingle:transports:ice-udp:1' pwd='ZBy4iSEBrtOPZucLWYVgkXfF' ufrag='+eiv'>
        <fingerprint xmlns='urn:xmpp:jingle:apps:dtls:0' setup='actpass' hash='sha-256'>
          D6:5B:8E:05:D0:CA:9C:95:F2:46:3B:1B:D3:35:58:37:21:66:58:FC:74:CE:50:1C:E2:6B:89:FC:FD:ED:4A:BA
        </fingerprint>
      </transport>
    </content>
    <content name='1' creator='initiator'>
      <description xmlns='urn:xmpp:jingle:apps:rtp:1' media='audio'>
        <payload-type channels='2' name='opus' clockrate='48000' id='111'>
          <parameter name='minptime' value='10' />
          <parameter name='useinbandfec' value='1' />
          <rtcp-fb xmlns='urn:xmpp:jingle:apps:rtp:rtcp-fb:0' type='transport-cc' />
        </payload-type>
        <payload-type channels='2' name='red' clockrate='48000' id='63' />
        <payload-type name='ISAC' clockrate='16000' id='103' />
        <payload-type name='ISAC' clockrate='32000' id='104' />
        <payload-type name='G722' clockrate='8000' id='9' />
        <payload-type name='ILBC' clockrate='8000' id='102' />
        <payload-type name='PCMU' clockrate='8000' id='0' />
        <payload-type name='PCMA' clockrate='8000' id='8' />
        <payload-type name='CN' clockrate='32000' id='106' />
        <payload-type name='CN' clockrate='16000' id='105' />
        <payload-type name='CN' clockrate='8000' id='13' />
        <payload-type name='telephone-event' clockrate='48000' id='110' />
        <payload-type name='telephone-event' clockrate='32000' id='112' />
        <payload-type name='telephone-event' clockrate='16000' id='113' />
        <payload-type name='telephone-event' clockrate='8000' id='126' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:ssrc-audio-level' id='14' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time' id='2' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01' id='4' />
        <rtp-hdrext xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' uri='urn:ietf:params:rtp-hdrext:sdes:mid' id='9' />
        <extmap-allow-mixed xmlns='urn:xmpp:jingle:apps:rtp:rtp-hdrext:0' />
        <source xmlns='urn:xmpp:jingle:apps:rtp:ssma:0' ssrc='250118607'>
          <parameter name='cname' value='R+145ZnPlH/vYmXs' />
          <parameter name='msid' value='- audio-track-d0744cf9-0efa-48f9-9362-8e88d8ce9bba' />
        </source>
        <rtcp-mux />
      </description>
      <transport xmlns='urn:xmpp:jingle:transports:ice-udp:1' pwd='ZBy4iSEBrtOPZucLWYVgkXfF' ufrag='+eiv'>
        <fingerprint xmlns='urn:xmpp:jingle:apps:dtls:0' setup='actpass' hash='sha-256'>
          D6:5B:8E:05:D0:CA:9C:95:F2:46:3B:1B:D3:35:58:37:21:66:58:FC:74:CE:50:1C:E2:6B:89:FC:FD:ED:4A:BA
        </fingerprint>
      </transport>
    </content>
  </jingle>
"""

transport_info_example = """
<jingle xmlns="urn:xmpp:jingle:1" sid="None" action="transport-info">
    <content name="audio" creator="initiator">
      <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" ufrag="kuQd" pwd="lKp/fqmTqACeBRPQzGl5Bdtz">
        <candidate port="48971" foundation="1081261693" component="1" priority="2122260223" type="host" generation="0" protocol="udp" ip="192.168.100.2" id="86e3a165-1a86-4c2e-af8a-c587bc0497e1" />
</transport>
</content>
</jingle>
"""

example_libdatachannel_audio_pc_sdp = "\n".join(
    [
        "v=0",
        "o=rtc 3561175088 0 IN IP4 127.0.0.1",
        "s=-",
        "t=0 0",
        "a=group:BUNDLE audio",
        "a=group:LS audio",
        "a=msid-semantic:WMS *",
        "a=setup:actpass",
        "a=ice-ufrag:gjAR",
        "a=ice-pwd:2KEOkaYmeanFRmdYdudc4b",
        "a=ice-options:ice2,trickle",
        "a=fingerprint:sha-256 8A:E1:22:E9:1D:86:19:B7:59:67:F5:B6:4C:CE:14:50:AB:7A:9E:6A:7B:F7:5F:DC:C9:96:D5:A7:86:61:24:F2",
        "m=audio 37490 UDP/TLS/RTP/SAVPF 0",
        "c=IN IP4 192.168.100.4",
        "a=mid:audio",
        "a=sendrecv",
        "a=rtcp:9 IN IP4 0.0.0.0",
        "a=rtcp:9 IN IP4 0.0.0.0",
        "a=rtcp-mux",
        "a=rtpmap:0 PCMU/8000",
        "a=candidate:1 1 UDP 2122317823 192.168.100.4 37490 typ host",
        "a=end-of-candidates",
        "",
    ]
)
example_libdatachannel_video_pc_sdp = "\n".join(
    [
        "v=0",
        "o=rtc 1726610164 0 IN IP4 127.0.0.1",
        "s=-",
        "t=0 0",
        "a=group:BUNDLE video",
        "a=group:LS video",
        "a=msid-semantic:WMS *",
        "a=setup:actpass",
        "a=ice-ufrag:lkuu",
        "a=ice-pwd:MpSvwmSFG3rMKUccPhZowT",
        "a=ice-options:ice2,trickle",
        "a=fingerprint:sha-256 CA:3A:7D:48:88:CF:57:1B:B3:10:8A:53:B0:3E:28:7C:AD:BA:25:F0:9E:7C:17:76:33:D5:32:AA:FC:E6:1B:DD",
        "m=video 57394 UDP/TLS/RTP/SAVPF 96",
        "c=IN IP4 192.168.100.4",
        "a=mid:video",
        "a=rtcp:9 IN IP4 0.0.0.0",
        "a=rtcp:9 IN IP4 0.0.0.0",
        "a=rtcp-mux",
        "a=rtpmap:96 VP8/90000",
        "a=candidate:1 1 UDP 2122317823 192.168.100.4 57394 typ host",
        "a=end-of-candidates",
    ]
)

xml_generated_from_example_libdatachannel_two_pcs = """
<jingle xmlns="urn:xmpp:jingle:1" sid="132" action="session-initiate">
  <content creator="initiator" name="audio">
    <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="audio">
      <payload-type id="0" name="PCMU" clockrate="8000" />
      <rtcp-mux />
    </description>
    <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" ufrag="gjAR" pwd="2KEOkaYmeanFRmdYdudc4b">
      <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" hash="sha-256" setup="actpass">8A:E1:22:E9:1D:86:19:B7:59:67:F5:B6:4C:CE:14:50:AB:7A:9E:6A:7B:F7:5F:DC:C9:96:D5:A7:86:61:24:F2</fingerprint>
      <candidate foundation="1" component="1" protocol="UDP" priority="2122317823" ip="192.168.100.4" port="37490" type="host" />
    </transport>
  </content>
  <content creator="initiator" name="video">
    <description xmlns="urn:xmpp:jingle:apps:rtp:1" media="video">
      <payload-type id="96" name="VP8" clockrate="90000" />
      <rtcp-mux />
    </description>
    <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" ufrag="lkuu" pwd="MpSvwmSFG3rMKUccPhZowT">
      <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" hash="sha-256" setup="actpass">CA:3A:7D:48:88:CF:57:1B:B3:10:8A:53:B0:3E:28:7C:AD:BA:25:F0:9E:7C:17:76:33:D5:32:AA:FC:E6:1B:DD</fingerprint>
      <candidate foundation="1" component="1" protocol="UDP" priority="2122317823" ip="192.168.100.4" port="57394" type="host" />
    </transport>
  </content>
</jingle>
"""


class TestXmppSdp(unittest.TestCase):
    maxDiff = None

    def _sorted_dict(self, unsorted_dict):
        return {key: value for key, value in sorted(unsorted_dict.items())}

    def unify(self, node):
        """
        strip element bodies, oder kids and attrs
        """
        node.attrs = self._sorted_dict(node.attrs)
        node.data = [datum.strip() for datum in node.data]
        key = [[kid.name, sorted(kid.attrs.items())] for kid in node.kids]
        node.kids = sorted(
            node.kids, key=lambda kid: [kid.name, sorted(kid.attrs.items())]
        )
        for k in node.kids:
            self.unify(k)

    @parameterized.expand(
        [(conversations_video_session_initiate_example,), (dino_video_input,)]
    )
    def test_sdp_jingle_split(self, xml_input_string):
        """
        Take example xmpp input, convert it to split sdp list and back,
        make sure no data is lost.
        """

        # omit what we don't care about, @id and @network:
        # https://xmpp.org/extensions/xep-0176.html#table-2
        xml_input_string = re.sub(
            '(candidate.+)id="[^"]*"(.*)', r"\1\2", xml_input_string
        )
        xml_input_string = re.sub(
            '(candidate.+)network="[^"]*"(.*)', r"\1\2", xml_input_string
        )

        original_example_input = XML2Node(xml_input_string)
        with suppress(ValueError):
            original_example_input.delChild(
                node=original_example_input.getTag("group")
            )
        self.unify(original_example_input)
        split_sdp_val = xmpp_sdp.jingle_to_split_sdp(original_example_input)
        self.assertEqual(len(split_sdp_val), 2)
        generated_jingle = xmpp_sdp.split_sdp_to_jingle(
            split_sdp_val, "session-initiate", "example-sid"
        )
        # FIXME?
        # convert to string and back - nbxmpp.Node is weird with
        # whether xmlns ends up in attrs otherwise
        generated_jingle = XML2Node(str(generated_jingle))
        self.unify(generated_jingle)

        self.assertEqual(
            original_example_input.__str__(1), generated_jingle.__str__(1)
        )

    # this doesn't work with dino input because candidates are different
    @parameterized.expand(
        [(conversations_video_session_initiate_example,), (dino_video_input,)]
    )
    def test_sdp_jingle(self, xml_input_string):
        """
        Take example xmpp input, convert it to sdp string and back,
        make sure no data is lost.
        """

        # omit what we don't care about, @id and @network:
        # https://xmpp.org/extensions/xep-0176.html#table-2
        xml_input_string = re.sub(
            '(candidate.+)id="[^"]*"(.*)', r"\1\2", xml_input_string
        )
        xml_input_string = re.sub(
            '(candidate.+)network="[^"]*"(.*)', r"\1\2", xml_input_string
        )

        original_example_input = XML2Node(xml_input_string)

        self.unify(original_example_input)
        sdp = xmpp_sdp.jingle_to_sdp(original_example_input)
        generated_jingle = xmpp_sdp.sdp_to_jingle(
            sdp, "session-initiate", "example-sid"
        )
        # convert to string and back - nbxmpp.Node is weird with
        # whether xmlns ends up in attrs otherwise
        generated_jingle = XML2Node(str(generated_jingle))
        self.unify(generated_jingle)

        self.assertEqual(
            original_example_input.__str__(1), generated_jingle.__str__(1)
        )

    def test_sdp_bad_jingle(self):
        original_example_input = XML2Node(
            conversations_video_session_initiate_example
        )
        with self.assertRaises(
            ValueError,
            msg="the original example input is formatted, i.e. contains spaces",
        ):
            xmpp_sdp.jingle_to_split_sdp(original_example_input)

    def test_candidate_jingle_to_sdp(self):
        self.assertEqual(
            xmpp_sdp.candidate_jingle_to_sdp(
                XML2Node(
                    """
                    <candidate port='37590' foundation='985767174' component='2'
                    priority='2122260222' type='host' generation='0'
                    protocol='udp' ip='192.168.100.2'
                    id='252b2050-039d-45b7-9ec1-32c5354644fc'/>
                    """
                )
            ),
            "candidate:985767174 2 udp 2122260222 192.168.100.2"
            " 37590 typ host generation 0",
        )

    def test_candidate_sdp_to_jingle(self):
        s = "candidate:1 1 UDP 2122317823 192.168.229.88 35945" " typ host"
        c = xmpp_sdp.candidate_sdp_to_jingle(s)
        self.assertEqual(c["foundation"], "1")
        self.assertEqual(c["component"], "1")
        self.assertEqual(c["protocol"], "UDP")
        self.assertEqual(c["priority"], "2122317823")
        self.assertEqual(c["ip"], "192.168.229.88")
        self.assertEqual(c["port"], "35945")
        self.assertEqual(c["type"], "host")

    def test_with_libdatachannel(self):
        audio_track_description = "\n".join(
            [
                "audio 9 UDP/TLS/RTP/SAVPF 0",
                "c=IN IP4 0.0.0.0",
                "a=rtpmap:0 PCMU/8000",
                "a=mid:audio",
                "a=sendrecv",
                "a=rtcp-mux",
                "a=rtcp:9 IN IP4 0.0.0.0",
            ]
        )
        pc = libdatachannel.PeerConnection()
        track = pc.add_track(audio_track_description)

        def when_pc_gathering_state_cb(st):
            if st == libdatachannel.GatheringState.GATHERING_COMPLETE:
                j = xmpp_sdp.sdp_to_jingle(
                    pc.local_description, "session-initiate", "1234"
                )
                self.assertNotIn("\r", str(j))
                loop.quit()

        pc.gathering_state_change_callback = when_pc_gathering_state_cb
        GLib.idle_add(pc.set_local_description)
        loop = GLib.MainLoop()
        loop.run()

    def test_with_libdatachannel_split(self):
        audio_track_description = "\n".join(
            [
                "audio 9 UDP/TLS/RTP/SAVPF 0",
                "c=IN IP4 0.0.0.0",
                "a=rtpmap:0 PCMU/8000",
                "a=mid:audio",
                "a=sendrecv",
                "a=rtcp-mux",
                "a=rtcp:9 IN IP4 0.0.0.0",
            ]
        )
        video_track_description = "\n".join(
            [
                "video 9 UDP/TLS/RTP/SAVPF 96",
                "a=mid:video",
                "c=IN IP4 0.0.0.0",
                "a=rtpmap:96 VP8/90000" "a=sendrecv",
                "a=rtcp-mux",
                "a=rtcp:9 IN IP4 0.0.0.0",
            ]
        )
        pc_audio = libdatachannel.PeerConnection()
        pc_video = libdatachannel.PeerConnection()
        track_audio = pc_audio.add_track(audio_track_description)
        track_video = pc_video.add_track(video_track_description)
        self.gathering = []  # we need to wait for both pcs to finish gathering

        def when_pc_gathering_state_cb(pc, st):
            if st != libdatachannel.GatheringState.GATHERING_COMPLETE:
                return
            self.gathering.append(pc)
            if len(self.gathering) < 2:
                return  # wait for both to finish
            j = xmpp_sdp.split_sdp_to_jingle(
                [pc_audio.local_description, pc_video.local_description],
                "session-initiate",
                "132",
            )
            split_sdp_value = xmpp_sdp.jingle_to_split_sdp(j)
            self.assertEqual(len(split_sdp_value), 2)
            self.assertListEqual(
                [
                    re.search(r"a=mid:(.*)", sdp).group(1)
                    for sdp in split_sdp_value
                ],
                ["audio", "video"],
            )

            self.assertNotIn("\r", str(j))
            loop.quit()

        pc_audio.gathering_state_change_callback = (
            lambda st: when_pc_gathering_state_cb(pc_audio, st)
        )
        pc_video.gathering_state_change_callback = (
            lambda st: when_pc_gathering_state_cb(pc_video, st)
        )
        GLib.idle_add(pc_audio.set_local_description)
        GLib.idle_add(pc_video.set_local_description)
        loop = GLib.MainLoop()
        loop.run()

    def test_sdp_split(self):
        result = xmpp_sdp.split_sdp_to_jingle(
            [
                example_libdatachannel_audio_pc_sdp,
                example_libdatachannel_video_pc_sdp,
            ],
            "session-initiate",
            "132",
        )
        result = XML2Node(str(result))
        should_be = XML2Node(xml_generated_from_example_libdatachannel_two_pcs)
        self.unify(result)
        self.unify(should_be)
        self.assertEqual(should_be.__str__(1), result.__str__(1))

    def test_candidate_sdp_to_jingle_transport_next_info(self):
        sdp = xmpp_sdp.jingle_to_split_sdp(XML2Node(dino_video_input))[0]
        res = xmpp_sdp.candidate_sdp_to_jingle_transport_info(
            "123",
            "candidate:1 1 UDP 2122317823 192.168.100.4 37490 typ host",
            sdp,
        ).__str__(1)
        for word in ("jingle", "content", "transport", "candidate", "ufrag"):
            self.assertIn(word, res)


class TestXmppSdpOrder(unittest.TestCase):
    def unify(self, node):
        """
        strip element bodies, oder kids and attrs
        """
        node.data = [datum.strip() for datum in node.data]
        for k in node.kids:
            self.unify(k)

    def test_jingle_to_sdp_pt_order_preserved(self):
        """jingle->sdp: pt order is preserved"""
        conv_input = XML2Node(conversations_video_session_initiate_example)
        self.unify(conv_input)
        res = xmpp_sdp.jingle_to_split_sdp(conv_input)
        orig_pts = self._collect_pts(conv_input)
        # print(res[1])
        self.assertSequenceEqual(
            re.search("m=.+ 9 UDP/TLS/RTP/SAVPF (.*)", res[0])
            .group(1)
            .split(" "),
            orig_pts[0],
        )
        self.assertSequenceEqual(
            re.search("m=.+ 9 UDP/TLS/RTP/SAVPF (.*)", res[1])
            .group(1)
            .split(" "),
            orig_pts[1],
        )

    def _collect_pts(self, jingle):
        orig_pts = []
        for c in jingle.iterTags("content"):
            desc = c.getTag("description")
            orig_pts.append([pt["id"] for pt in desc.iterTags("payload-type")])
        return orig_pts

    def test_sdp_to_jingle_and_back_pt_order_preserved(self):
        """sdp->jingle: pt order is preserved"""
        conv_input = XML2Node(conversations_video_session_initiate_example)
        self.unify(conv_input)
        split_sdp = xmpp_sdp.jingle_to_split_sdp(conv_input)

        res = xmpp_sdp.split_sdp_to_jingle(
            split_sdp, "session-initiate", "1234"
        )
        self.assertSequenceEqual(
            self._collect_pts(res), self._collect_pts(conv_input)
        )

    def test_sdp_to_jingle_order_preserved(self):
        sdp = "\n".join(
            [
                "v=0",
                "o=rtc 3415081166 0 IN IP4 127.0.0.1",
                "s=-",
                "t=0 0",
                "a=group:BUNDLE audio",
                "a=group:LS audio",
                "a=msid-semantic:WMS *",
                "a=setup:actpass",
                "a=ice-ufrag:i2T3",
                "a=ice-pwd:qroI0GxzU78MjmOYTOT2kd",
                "a=ice-options:ice2,trickle",
                "a=fingerprint:sha-256 EA:20:AE:72:7D:A1:D6:F6:70:76:DC:A2:36:66:68:BA:D7:54:11:2F:74:4B:F7:57:A3:66:B7:43:43:83:B1:A5",
                "m=audio 54468 UDP/TLS/RTP/SAVPF 8 0 9 96",
                "c=IN IP4 192.168.100.4",
                "a=mid:audio",
                "a=rtcp-mux",
                "a=rtpmap:0 PCMU/8000",
                "a=rtpmap:8 PCMA/8000",
                "a=rtpmap:9 G722/8000",
                "a=rtpmap:96 telephone-event/8000",
                "a=candidate:1 1 UDP 2122317823 192.168.100.4 54468 typ host",
                "a=end-of-candidates",
            ]
        )
        self.assertSequenceEqual(
            self._collect_pts(
                xmpp_sdp.split_sdp_to_jingle([sdp], "session-initiate", "123")
            ),
            ["8 0 9 96".split()],
        )

sample_libdatachannel_application_sdp="""
v=0
o=rtc 1108392641 0 IN IP4 127.0.0.1
s=-
t=0 0
a=group:BUNDLE 0
a=msid-semantic:WMS *
a=setup:actpass
a=ice-ufrag:9mJU
a=ice-pwd:gEdM8c3kKMaKtfJR4igwsz
a=ice-options:ice2,trickle
a=fingerprint:sha-256 18:59:43:8A:6D:AA:DF:FE:93:57:20:D9:1E:FF:C1:0A:17:E2:66:AC:BA:93:68:79:93:89:53:BB:6D:62:34:30
m=application 54689 UDP/DTLS/SCTP webrtc-datachannel
c=IN IP4 192.168.100.4
a=mid:0
a=sendrecv
a=sctp-port:5000
a=max-message-size:262144
a=candidate:1 1 UDP 2122317823 192.168.100.4 54689 typ host
a=end-of-candidates
"""

sample_file_transfer_session_initiate="""
<jingle sid="Nu0lPv07EN8O5Wn7jVRszA" action="session-initiate" xmlns="urn:xmpp:jingle:1">
    <content name="0" creator="initiator" senders="initiator" xmlns="urn:xmpp:jingle:1">
      <description xmlns="urn:xmpp:jingle:apps:file-transfer:5">
        <file xmlns="urn:xmpp:jingle:apps:file-transfer:5">
          <name>af9742ee-85d2-46b6-ba48-e72ffbbbd221.jpg</name>
          <size>65751</size>
          <mediaType>image/jpeg</mediaType>
        </file>
      </description>
      <transport sctp-port="5000" max-message-size="262144" xmlns="urn:xmpp:jingle:transports:webrtc-datachannel:1">
        <transport pwd="8pCYADXbCZECDEIF43PF0cMB" ufrag="G7kH" xmlns="urn:xmpp:jingle:transports:ice-udp:1">
          <fingerprint setup="actpass" hash="sha-256" xmlns="urn:xmpp:jingle:apps:dtls:0">0D:BD:79:8A:8C:0E:93:B8:B2:B6:F1:7A:6A:07:D2:2B:D4:33:07:4F:30:3F:B7:65:F8:85:08:DE:E7:61:5C:F4</fingerprint>
          <trickle xmlns="http://gultsch.de/xmpp/drafts/jingle/transports/ice-udp/option"/>
          <renomination xmlns="http://gultsch.de/xmpp/drafts/jingle/transports/ice-udp/option"/>
        </transport>
      </transport>
    </content>
    <group semantics="BUNDLE" xmlns="urn:xmpp:jingle:apps:grouping:0">
      <content name="0"/>
    </group>
  </jingle>
"""
c_ft_sdp="""
v=0
o=- 132571271137347081 2 IN IP4 127.0.0.1
s=-
t=0 0
a=group:BUNDLE 0
a=extmap-allow-mixed
a=msid-semantic: WMS
m=application 9 UDP/DTLS/SCTP webrtc-datachannel
c=IN IP4 0.0.0.0
a=ice-ufrag:oElK
a=ice-pwd:JVbeDULle457szIV5rmHflTl
a=ice-options:trickle renomination
a=fingerprint:sha-256 B9:E1:B0:90:70:54:75:71:88:E7:54:54:38:D0:1C:A1:88:4D:C4:86:F0:DC:2B:38:5A:23:01:98:37:77:18:04
a=setup:actpass
a=mid:0
a=sctp-port:5000
a=max-message-size:262144
a=ice-options:trickle
"""
# not "a=ice-options:trickle" is added artificially
c_ft_jingle="""
  <jingle xmlns="urn:xmpp:jingle:1" sid="owKDD0qV1wbmycvPX3JVxA" action="session-initiate">
    <content name="0" creator="initiator" senders="initiator">
      <description xmlns="urn:xmpp:jingle:apps:file-transfer:5">
        <file>
          <name>efb90df4-8525-41e0-9b17-e91dc5ccf498.jpg</name>
          <size>99427</size>
          <mediaType>image/jpeg</mediaType>
        </file>
      </description>
      <transport xmlns="urn:xmpp:jingle:transports:webrtc-datachannel:1" sctp-port="5000" max-message-size="262144">
        <transport xmlns="urn:xmpp:jingle:transports:ice-udp:1" pwd="JVbeDULle457szIV5rmHflTl" ufrag="oElK">
          <fingerprint xmlns="urn:xmpp:jingle:apps:dtls:0" setup="actpass" hash="sha-256">B9:E1:B0:90:70:54:75:71:88:E7:54:54:38:D0:1C:A1:88:4D:C4:86:F0:DC:2B:38:5A:23:01:98:37:77:18:04</fingerprint>
          <trickle xmlns="http://gultsch.de/xmpp/drafts/jingle/transports/ice-udp/option" />
          <renomination xmlns="http://gultsch.de/xmpp/drafts/jingle/transports/ice-udp/option" />
        </transport>
     </transport>
     </content>
    <group xmlns="urn:xmpp:jingle:apps:grouping:0" semantics="BUNDLE">
      <content name="0" />
    </group>
</jingle>
"""

class WebRtcFileTransferTest(unittest.TestCase):
    def test_jingle_content_node_to_sdp_m_application(self):
        jingle=XML2Node(c_ft_jingle)
        sdp_lines=xmpp_sdp.jingle_content_node_to_sdp_m_application(jingle.getTag('content'))
        orig_sdp_lines=c_ft_sdp
        self.assertFalse(set(sdp_lines.split('\n')) - set(orig_sdp_lines.split('\n')))

    def test_sdp_application_m_to_jingle(self):
        r=xmpp_sdp.sdp_application_m_to_jingle(c_ft_sdp, sid='123', action='session-initiate').__str__(1)
        for sanity_check in ('sctp-port', 'max-message-size', 'webrtc'):
            self.assertIn(sanity_check, r)

