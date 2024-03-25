import unittest
from nbxmpp.simplexml import XML2Node
from gajim.common.jingle_bells import xmpp_sdp
from gajim.common.jingle_bells import codec_util

class FilterCodecsTestCase(unittest.TestCase):
    def test(self):
        jingle = XML2Node(conversations_video_session_initiate_example)
        res = codec_util.filter_codecs(jingle)
        for unsupported in [
            "rtx",
            "rtx",
            "AV1",
            "rtx",
            "H264",
            "rtx",
            "red",
            "rtx",
            "ulpfec",
        ]:
            self.assertNotIn(f'"{unsupported}"', res)
        self.assertNotIn('hdrext', res)


class GetDecodeBinDescriptionTestCase(unittest.TestCase):
    def test_get_encode_bin_description(self):
        audio_sdp = xmpp_sdp.split_sdp(sample_video_sdp_conv)[1]
        self.assertListEqual(
            codec_util.get_encode_bin_description("audio", "opus", audio_sdp).split(" ! "),
            [
                "audioconvert name=lol",
                "audioresample name=lol_resample",
                "queue",
                "opusenc audio-type=voice inband-fec=true name=lol_encode",
                "rtpopuspay pt=111 name=lol_rtp_pay",
            ],
        )

        self.assertListEqual(
            codec_util.get_encode_bin_description("audio", "PCMU", audio_sdp).split(" ! "),
            [
                "audioconvert name=lol",
                "audioresample name=lol_resample",
                "queue",
                "mulawenc name=lol_encode",
                "rtppcmupay pt=0 name=lol_rtp_pay",
            ],
        )

    def test_get_decode_bin_description(self):
        audio_sdp = xmpp_sdp.split_sdp(sample_video_sdp_conv)[1]
        self.assertListEqual(
            codec_util.get_decode_bin_description("audio", "opus", audio_sdp).split(" ! "),
            [
                "queue",
                "rtpopusdepay name=lol_rtp_depay",
                "opusdec use-inband-fec=true name=lol_opus_decode",
                "audioconvert name=lol_convert",
                "audioresample",
            ],
        )
        self.assertListEqual(
            codec_util.get_decode_bin_description("audio", "pcmu", audio_sdp).split(" ! "),
            [
                "queue",
                "rtppcmudepay name=lol_rtp_depay",
                "mulawdec name=lol_pcmu_decode",
                "audioconvert name=lol_convert",
                "audioresample",
            ],
        )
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


sample_video_sdp_conv = """v=0
o=- 8770656990916039506 2 IN IP4 127.0.0.1
s=-
t=0 0
a=msid-semantic: WMS my-media-stream
m=video 9 UDP/TLS/RTP/SAVPF 122 123 124 125 127 35 36 96 97 98 99
c=IN IP4 0.0.0.0
a=mid:0
a=ice-ufrag:+eiv
a=ice-pwd:ZBy4iSEBrtOPZucLWYVgkXfF
a=ice-options:trickle
a=fingerprint:sha-256 D6:5B:8E:05:D0:CA:9C:95:F2:46:3B:1B:D3:35:58:37:21:66:58:FC:74:CE:50:1C:E2:6B:89:FC:FD:ED:4A:BA
a=setup:actpass
a=rtpmap:122 rtx/90000
a=fmtp:122 apt=123
a=rtpmap:123 red/90000
a=rtpmap:124 rtx/90000
a=fmtp:124 apt=127
a=rtpmap:125 ulpfec/90000
a=rtpmap:127 H264/90000
a=fmtp:127 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42e01f
a=rtcp-fb:127 ccm fir
a=rtcp-fb:127 nack pli
a=rtcp-fb:127 goog-remb
a=rtcp-fb:127 nack
a=rtcp-fb:127 transport-cc
a=rtpmap:35 AV1/90000
a=rtcp-fb:35 ccm fir
a=rtcp-fb:35 nack pli
a=rtcp-fb:35 goog-remb
a=rtcp-fb:35 nack
a=rtcp-fb:35 transport-cc
a=rtpmap:36 rtx/90000
a=fmtp:36 apt=35
a=rtpmap:96 VP8/90000
a=rtcp-fb:96 ccm fir
a=rtcp-fb:96 nack pli
a=rtcp-fb:96 goog-remb
a=rtcp-fb:96 nack
a=rtcp-fb:96 transport-cc
a=rtpmap:97 rtx/90000
a=fmtp:97 apt=96
a=rtpmap:98 VP9/90000
a=rtcp-fb:98 ccm fir
a=rtcp-fb:98 nack pli
a=rtcp-fb:98 goog-remb
a=rtcp-fb:98 nack
a=rtcp-fb:98 transport-cc
a=rtpmap:99 rtx/90000
a=fmtp:99 apt=98
a=extmap:1 urn:ietf:params:rtp-hdrext:toffset
a=extmap:2 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time
a=extmap:3 urn:3gpp:video-orientation
a=extmap:4 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01
a=extmap:5 http://www.webrtc.org/experiments/rtp-hdrext/playout-delay
a=extmap:6 http://www.webrtc.org/experiments/rtp-hdrext/video-content-type
a=extmap:7 http://www.webrtc.org/experiments/rtp-hdrext/video-timing
a=extmap:8 http://www.webrtc.org/experiments/rtp-hdrext/color-space
a=extmap:9 urn:ietf:params:rtp-hdrext:sdes:mid
a=extmap:10 urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id
a=extmap:11 urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id
a=ssrc-group:FID 1393108721 2576403117
a=ssrc:1393108721 cname:R+145ZnPlH/vYmXs
a=ssrc:1393108721 msid:- video-track-ee82d28e-1892-49bb-af31-61fdc40fb491
a=ssrc:2576403117 cname:R+145ZnPlH/vYmXs
a=ssrc:2576403117 msid:- video-track-ee82d28e-1892-49bb-af31-61fdc40fb491
a=sendrecv
a=rtcp-mux
a=extmap-allow-mixed
m=audio 9 UDP/TLS/RTP/SAVPF 0 102 103 104 105 106 110 111 112 113 126 13 63 8 9
c=IN IP4 0.0.0.0
a=mid:1
a=ice-ufrag:+eiv
a=ice-pwd:ZBy4iSEBrtOPZucLWYVgkXfF
a=ice-options:trickle
a=fingerprint:sha-256 D6:5B:8E:05:D0:CA:9C:95:F2:46:3B:1B:D3:35:58:37:21:66:58:FC:74:CE:50:1C:E2:6B:89:FC:FD:ED:4A:BA
a=setup:actpass
a=rtpmap:111 opus/48000/2
a=fmtp:111 minptime=10;useinbandfec=1
a=rtcp-fb:111 transport-cc
a=rtpmap:63 red/48000/2
a=rtpmap:103 ISAC/16000
a=rtpmap:105 CN/16000
a=rtpmap:113 telephone-event/16000
a=rtpmap:104 ISAC/32000
a=rtpmap:106 CN/32000
a=rtpmap:112 telephone-event/32000
a=rtpmap:110 telephone-event/48000
a=rtpmap:0 PCMU/8000
a=rtpmap:102 ILBC/8000
a=rtpmap:126 telephone-event/8000
a=rtpmap:13 CN/8000
a=rtpmap:8 PCMA/8000
a=rtpmap:9 G722/8000
a=extmap:2 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time
a=extmap:4 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01
a=extmap:9 urn:ietf:params:rtp-hdrext:sdes:mid
a=extmap:14 urn:ietf:params:rtp-hdrext:ssrc-audio-level
a=ssrc:250118607 cname:R+145ZnPlH/vYmXs
a=ssrc:250118607 msid:- audio-track-d0744cf9-0efa-48f9-9362-8e88d8ce9bba
a=sendrecv
a=rtcp-mux
a=extmap-allow-mixed
.v=0
o=- 8770656990916039506 2 IN IP4 127.0.0.1
s=-
t=0 0
a=msid-semantic: WMS my-media-stream
m=audio 9 UDP/TLS/RTP/SAVPF 0
c=IN IP4 0.0.0.0
a=mid:audio
a=ice-ufrag:vV4l
a=ice-pwd:Ikn/Dwv9e4oK0TXOVqw2Nm
a=ice-options:trickle
a=fingerprint:sha-256 CD:51:91:5A:8D:93:59:41:81:B9:70:5B:54:63:D7:DA:3D:B2:2D:53:8C:95:1A:98:E4:D3:EC:E3:DF:1C:AE:92
a=setup:active
a=candidate:1 1 udp 2015363327 192.168.100.4 34586 typ host generation 0
a=candidate:3 1 udp 1679819007 188.169.140.131 34586 typ srflx raddr 192.168.100.4 rport 34586 generation 0
a=candidate:4 1 udp 505413887 136.243.32.116 49755 typ relay raddr 192.168.100.4 rport 34586 generation 0
a=candidate:1 2 udp 2015363326 192.168.100.4 41693 typ host generation 0
a=candidate:3 2 udp 1679819006 188.169.140.131 41693 typ srflx raddr 192.168.100.4 rport 41693 generation 0
a=candidate:4 2 udp 505413886 136.243.32.116 49566 typ relay raddr 192.168.100.4 rport 41693 generation 0
a=rtpmap:0 PCMU/8000
a=sendrecv
a=rtcp-mux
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
a=rtcp-mux"""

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
