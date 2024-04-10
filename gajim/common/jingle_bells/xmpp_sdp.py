import re

import nbxmpp
from nbxmpp.simplexml import XML2Node

"""
jingle_to_sdp, sdp_to_jingle - convert one jingle into one sdp and back, like:
    <jingle>
        <content>
        </content>
        <content>
        </content>
    </jingle>
is converted into:
    v=0
    ...
    m=
    ...
    m=
and back

jingle_to_split_sdp, split_sdp_to_jingle - convert one jingle into a list of sdp
and a list of sdp into one jingle, like:
    <jingle>
        <content>
        </content>
        <content>
        </content>
    </jingle>
is converted into:
    ['v=0\n...m=....', 'v=0\n...m=...']
"""


def candidate_sdp_to_jingle_transport_info(session_id, cand_sdp, medium):
    """'candidate:1 1 UDP ...' -> '<transport-info ...>'"""
    jingle = nbxmpp.Node(
        tag="jingle",
        attrs={
            "xmlns": "urn:xmpp:jingle:1",
            "sid": session_id,
            "action": 'transport-info',
        },
    )
    jingle.addChild(
        "content",
        {
            "creator": "initiator",
            "name": re.search(r"a=mid:(.*)", medium)[1],
        },
    ).addChild(node=get_transport_node(medium)).addChild(
        node=candidate_sdp_to_jingle(cand_sdp)
    )
    return jingle


def candidate_sdp_to_jingle(sdp: str) -> nbxmpp.Node:
    """'candidate:1 1 UDP ...' -> '<candidate foundation="1" .../>'"""
    parts = sdp.split(":", 1)[1].split(" ")
    node = nbxmpp.Node("candidate")
    for i, attr in enumerate(_CAND_SDP_FIXED_ATTR_NAMES):
        node[attr] = parts[i]
        rest = parts[len(_CAND_SDP_FIXED_ATTR_NAMES) :]
    # iterate groups
    helper_iter = iter(rest)
    for k, v in zip(helper_iter, helper_iter):
        node[_CAND_SDP_TO_JINGLE_ATTR_NAMES[k]] = v

    return node


def candidate_jingle_to_sdp(node: nbxmpp.Node) -> str:
    """'<candidate foundation="1" .../>' -> 'candidate:1 1 UDP ...'"""
    attr_vals = [node[key] for key in _CAND_SDP_FIXED_ATTR_NAMES]
    attr_vals[2] = attr_vals[2].lower()  # protocol
    assert attr_vals[2] == "udp", "Incorrect protocol"
    additional = " ".join(
        [
            f"{new} {node[orig]}"
            for (orig, new) in _CAND_JINGLE_TO_SDP_ATTR_NAMES.items()
            if node[orig] is not None
        ]
    )
    attr_vals.append(additional)
    return "candidate:" + " ".join(attr_vals)


def jingle_content_node_to_sdp_m_application(content_node: nbxmpp.Node) -> str:
    """<content> -> 'm=application ...'"""
    if content_node["creator"] not in ("initiator", None):
        raise NotImplementedError("creator")
    if content_node["senders"] not in ("initiator", None):
        raise NotImplementedError("senders")

    webrtc_tr_node = content_node.getTag("transport")
    builder = [
        ("m=application 9 UDP/DTLS/SCTP webrtc-datachannel",),
        ("a=mid:", content_node["name"]),
        ("a=sctp-port:", webrtc_tr_node["sctp-port"]),
        ("a=max-message-size:", webrtc_tr_node["max-message-size"]),
    ] + _jingle_transport_node_to_sdp(webrtc_tr_node.getTag("transport"))

    return "\n".join(["".join(line) for line in builder])

def sdp_application_m_to_jingle(sdp, sid, action, ):
    jingle=nbxmpp.Node("urn:xmpp:jingle:1 jingle", attrs={'sid':sid,'action':action})
    
    content_node = jingle.addChild(
            "content",
            {
                "creator": "initiator",
                "name": re.search(r"a=mid:(.*)", sdp)[1],
            },
        )
    # description_node = content_node.addChild(
    #     "urn:xmpp:jingle:apps:file-transfer:5 description"
    # )
    # file_node=description_node.addChild('urn:xmpp:jingle:apps:file-transfer:5 file')
    # file_node.addChild('name', payload=name)
    # file_node.addChild('size', payload=size)
    # file_node.addChild('mediaType', payload=media_type)
    webrtc_tr_node=nbxmpp.Node("urn:xmpp:jingle:transports:webrtc-datachannel:1 transport",
                               attrs={
                                   'sctp-port':re.search(r"a=sctp-port:(.*)", sdp)[1],
                                   'max-message-size':re.search(r"a=max-message-size:(.*)", sdp)[1],
                               })
    content_node.addChild(node=webrtc_tr_node)
    tr_node=get_transport_node(sdp)
    _fill_transport_node_from_sdp(sdp,tr_node)
    webrtc_tr_node.addChild(node=tr_node)
    return jingle


def _jingle_transport_node_to_sdp(tr_node):
    """<transport> -> [['a=ice-ufrag:', '...'], ['a=ice-pwd:', '...']]"""
    builder = []
    builder.append(["a=ice-options:trickle"])
    builder.append(["a=ice-ufrag:", tr_node["ufrag"]])
    builder.append(["a=ice-pwd:", tr_node["pwd"]])

    if fp_node := tr_node.getTag("fingerprint"):
        builder.append(
            [
                "a=fingerprint:",
                _attr(fp_node["hash"]),
                " ",
                _attr(fp_node.data[0]),
            ]
        )
        if fp_node["setup"]:
            builder.append(["a=setup:", _attr(fp_node["setup"])])

    for cand_node in tr_node.iterTags("candidate"):
        builder.append(["a=", candidate_jingle_to_sdp(cand_node)])
    return builder


def jingle_content_node_to_sdp_m(content_node: nbxmpp.Node) -> str:
    """<content> -> 'm=audio|video...a=...'"""
    builder = []
    desc_node = content_node.getTag("description")
    # "m=video 9 UDP/TLS/RTP/SAVPF 122 123 124 125 127 35 398 99"
    builder.append(
        [
            "m=",
            _attr(desc_node["media"]),
            " 9 UDP/TLS/RTP/SAVPF ",
            " ".join(
                [_attr(pt["id"]) for pt in desc_node.iterTags("payload-type")]
            ),
        ]
    )
    builder.append(["c=IN IP4 0.0.0.0"])
    builder.append(["a=mid:", _attr(content_node["name"])])
    builder += _jingle_transport_node_to_sdp(content_node.getTag("transport"))

    for pt_node in desc_node.iterTags("payload-type"):
        line = [
            "a=rtpmap:",
            _attr(pt_node["id"]),
            " ",
            _attr(pt_node["name"]),
        ]
        if pt_node["clockrate"]:
            line += [
                "/",
                _attr(pt_node["clockrate"]),
            ]
        if pt_node["channels"]:
            line.extend(["/", pt_node["channels"]])
        builder.append(line)

        # "a=fmpt: ..."
        params = [
            f"{_attr(p['name'])}={_attr(p['value'])}"
            for p in pt_node.iterTags("parameter")
        ]
        if params:
            builder.append(["a=fmtp:", pt_node["id"], " ", ";".join(params)])
        # "a=rtcp-fb:..."
        for fb in pt_node.iterTags("rtcp-fb"):
            builder.append(
                (
                    "a=rtcp-fb:",
                    " ".join(
                        [pt_node["id"], fb["type"]]
                        + ([fb["subtype"]] if fb["subtype"] else [])
                    ),
                )
            )
        for trrInt in pt_node.iterTags("rtcp-fb-trr-int"):
            raise NotImplementedError(trrInt)
    for fb in desc_node.iterTags("rtcp-fb"):
        raise NotImplementedError
    for trrInt in desc_node.iterTags("rtcp-fb-trr-int"):
        raise NotImplementedError
    for hdrext_node in sorted(
        desc_node.iterTags("rtp-hdrext"), key=lambda hdr: int(hdr["id"])
    ):
        builder.append(
            [
                "a=extmap:",
                _attr(hdrext_node["id"]),
                " ",
                _attr(hdrext_node["uri"]),
            ]
        )
    for ssrc_g_node in desc_node.iterTags("ssrc-group"):
        builder.append(
            [
                "a=ssrc-group:",
                _attr(ssrc_g_node["semantics"]),
                " ",
                " ".join(
                    [_attr(s["ssrc"]) for s in ssrc_g_node.iterTags("source")]
                ),
            ]
        )
    for source_node in desc_node.iterTags("source"):
        for p_node in source_node.iterTags("parameter"):
            builder.append(
                [
                    "a=ssrc:",
                    source_node["ssrc"],
                    " ",
                    p_node["name"],
                    ":",
                    p_node["value"],
                ]
            )
    senders = content_node["senders"]
    builder.append(
        [
            "a=",
            {"both": "sendrecv", None: "sendrecv", "none": "inactive"}[senders],
        ]
    )
    # TODO:
    # if the above doesn't work, Conversations does something like:
    # or {
    #     (True, "initiator"): "sendonly",
    #     (False, "responder"): "sendonly",
    #     (True, "responder"): "recvonly",
    #     (False, "initiator"): "recvonly",
    # }[(is_initiator, senders)],
    if desc_node.getTag("rtcp-mux"):
        builder.append(["a=rtcp-mux"])
    if desc_node.getTag("extmap-allow-mixed"):
        builder.append(["a=extmap-allow-mixed"])
    return "\n".join(["".join(line) for line in builder])


def jingle_to_split_sdp(jingle: nbxmpp.Node, is_initiator=True) -> list:
    return [
        "\n".join(
            [
                "v=0",
                "o=- 8770656990916039506 2 IN IP4 127.0.0.1",
                "s=-",
                "t=0 0",
                jingle_content_node_to_sdp_m(content_node),
            ]
        )
        for content_node in jingle.iterTags("content")
    ]


def split_sdp(sdp):
    assert not re.search(r"a=group:(.*?) (.*)", sdp)
    before_media = re.match(r".+?(?=\nm=)", sdp, re.DOTALL).group()
    media = re.findall(r"m=.+?(?=m=|$)", sdp, re.DOTALL)
    return [f"{before_media}\n{medium}" for medium in media]


def split_sdp_to_jingle(split_sdp: list, action, session_id) -> nbxmpp.Node:
    split_sdp = [sdp.replace("\r\n", "\n") for sdp in split_sdp]
    jingle = nbxmpp.Node(
        tag="jingle",
        attrs={
            "xmlns": "urn:xmpp:jingle:1",
            "sid": session_id,
            "action": action,
        },
    )
    for sdp in split_sdp:
        _populate_jingle_with_media(jingle, sdp)
    return jingle


def jingle_to_sdp(jingle: nbxmpp.Node, is_initiator=True) -> str:
    # <jingle ...> ...</jingle> -> 'v=0...'
    builder = [
        "v=0",
        "o=- 8770656990916039506 2 IN IP4 127.0.0.1",
        "s=-",
        "t=0 0",
    ]
    if group := jingle.getTag("group"):
        builder.append(
            [
                "a=group:",
                _attr(group["semantics"]),
                " ",
                " ".join(
                    [
                        _attr(content["name"])
                        for content in group.iterTags("content")
                    ]
                ),
            ]
        )
    builder.append(["a=msid-semantic: WMS my-media-stream"])
    for content_node in jingle.iterTags("content"):
        builder += [jingle_content_node_to_sdp_m(content_node)]
    return "\n".join(["".join(line) for line in builder])


def _populate_jingle_with_media(jingle, sdp):
    before_media = re.match(r".+?(?=\nm=)", sdp, re.DOTALL).group()
    # we get ['m=video ...', 'm=audio ...']
    media = re.findall(r"m=.+?(?=m=|$)", sdp, re.DOTALL)

    # remember rtcp_fbs to sort them into payload-types
    for medium in media:
        medium = f"{before_media}\n{medium}"
        content_node = jingle.addChild(
            "content",
            {
                "creator": "initiator",
                "name": re.search(r"a=mid:(.*)", medium)[1],
            },
        )
        description_node = content_node.addChild(
            "urn:xmpp:jingle:apps:rtp:1 description",
            {"media": re.search("m=(.*?) ", medium).group(1)},
        )
        # we want payload-types to come in order
        pts = (
            re.search(r"m=.+ \d+ UDP/TLS/RTP/SAVPF (.*)", medium)
            .group(1)
            .split()
        )
        for id_ in pts:
            name, clockrate, channels = re.search(
                f"a=rtpmap:{id_} (.*?)/(\d+)/?(\d+)?", medium
            ).groups()
            pt_node = description_node.addChild(
                "payload-type",
                {"id": id_, "name": name, "clockrate": clockrate},
            )
            if channels:
                pt_node["channels"] = channels
            for params in re.findall(f"a=fmtp:{id_} (.*)", medium):
                for name, value in re.findall(
                    r"([\w-]*?)=(.*?)(?=$|;)", params
                ):
                    pt_node.addChild(
                        "parameter", {"name": name, "value": value}
                    )
            for type_, subtype in re.findall(
                f"a=rtcp-fb:{id_}\ ([\w-]+) ?(\w+)?", medium
            ):
                rtcp_fb_node = pt_node.addChild(
                    "urn:xmpp:jingle:apps:rtp:rtcp-fb:0 rtcp-fb",
                    {"type": type_},
                )
                if subtype:
                    rtcp_fb_node["subtype"] = subtype
                if (
                    rtcp_fb_node["type"] == "trr-int"
                    and rtcp_fb_node["subtype"]
                ):
                    raise NotImplementedError

        for id_, uri in re.findall(r"a=extmap:(.*?) (.*)", medium):
            description_node.addChild(
                "urn:xmpp:jingle:apps:rtp:rtp-hdrext:0 rtp-hdrext",
                {"id": id_, "uri": uri},
            )
        if re.search(r"a=extmap-allow-mixed", sdp):
            description_node.addChild(
                "urn:xmpp:jingle:apps:rtp:rtp-hdrext:0" " extmap-allow-mixed"
            )
        for semantics, ssrc_ids in set(
            re.findall(r"a=ssrc-group:(.*?) (.*)", medium)
        ):
            group = description_node.addChild(
                "urn:xmpp:jingle:apps:rtp:ssma:0 ssrc-group",
                {"semantics": semantics},
            )
            for ssrc_id in ssrc_ids.split():
                group.addChild("source", {"ssrc": ssrc_id})

        for ssrc_id in set(re.findall(r"a=ssrc:(.*?) ", medium)):
            # pick out only unique ones, then search
            # for parameters for each
            ssrc_node = description_node.addChild(
                "urn:xmpp:jingle:apps:rtp:ssma:0 source", {"ssrc": ssrc_id}
            )
            for name, value in re.findall(
                f"a=ssrc:{ssrc_id} (.*?):(.*)", medium
            ):
                ssrc_node.addChild("parameter", {"name": name, "value": value})

        if re.search(r"a=rtcp-mux", sdp):
            description_node.addChild("rtcp-mux")

        transport_node = content_node.addChild(node=get_transport_node(medium))
        _fill_transport_node_from_sdp(medium, transport_node)


def get_transport_node(medium):
    transport_node = nbxmpp.Node(
        "urn:xmpp:jingle:transports:ice-udp:1 transport"
    )
    transport_node["ufrag"] = re.search(r"a=ice-ufrag:(.*)", medium)[1]
    transport_node["pwd"] = re.search(r"a=ice-pwd:(.*)", medium)[1]
    return transport_node


def _fill_transport_node_from_sdp(medium, transport_node):
    if re.search(r"a=fingerprint:(.*)", medium) and re.search(
            r"a=setup:(.*)", medium
        ):
            fingerprint_node = transport_node.addChild(
                "urn:xmpp:jingle:apps:dtls:0 fingerprint"
            )
            fingerprint_node["hash"], fprint_body = re.search(
                r"a=fingerprint:(.+) (.*)", medium
            ).groups()
            fingerprint_node["setup"] = re.search(
                r"a=setup:(.*)", medium
            ).groups()[0]
            fingerprint_node.data.append(fprint_body)
    for cand_sdp in re.findall(r"a=(candidate.*)", medium):
        transport_node.addChild(node=candidate_sdp_to_jingle(cand_sdp))


def sdp_to_jingle(sdp, action, session_id):
    sdp = sdp.replace("\r\n", "\n")
    jingle = nbxmpp.Node(
        tag="jingle",
        attrs={
            "xmlns": "urn:xmpp:jingle:1",
            "sid": session_id,
            "action": action,
        },
    )
    if m := re.search(r"a=group:(.*?) (.*)", sdp):
        group = jingle.addChild(
            "urn:xmpp:jingle:apps:grouping:0 group", {"semantics": m[1]}
        )
        for content_name in m[2].split():
            group.addChild("content", attrs={"name": content_name})
    _populate_jingle_with_media(jingle, sdp)
    return jingle


def _attr(val):
    # assert value is safe for use in sdp attribute
    if val is None:
        raise ValueError("Tried to pass None")
    if re.search(r"\s", val):
        raise ValueError(f'space char in "{val}"')
    return val


_CAND_SDP_TO_JINGLE_ATTR_NAMES = {
    "typ": "type",
    "raddr": "rel-addr",
    "rport": "rel-port",
    "generation": "generation",
    "ufrag": "ufrag",
}
_CAND_JINGLE_TO_SDP_ATTR_NAMES = {
    v: k for k, v in _CAND_SDP_TO_JINGLE_ATTR_NAMES.items()
}
_CAND_SDP_FIXED_ATTR_NAMES = (
    "foundation",
    "component",
    "protocol",
    "priority",
    "ip",
    "port",
)
