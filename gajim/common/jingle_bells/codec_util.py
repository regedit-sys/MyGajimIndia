import re


def get_encode_bin_description(media, codec, sdp):
    base_name = "lol"
    codec = codec.lower()

    codec_id, freq, channels = re.search(
        f"a=rtpmap:(\d+) {codec}/(\d+)/?(\d+)?", sdp, re.IGNORECASE
    ).groups()

    encode_args = {
        # H264
        "msdkh264enc": " rate-control=vbr",
        "vaapih264enc": " rate-control=vbr",
        "x264enc": " byte-stream=1 speed-preset=ultrafast tune=zerolatency bframes=0 cabac=false dct8x8=false",
        # VP8
        "vaapivp8enc": " rate-control=vbr target-percentage=90",
        "msdkvp8enc": " rate-control=vbr target-percentage=90",
        "vp8enc": " deadline=1 error-resilient=3 lag-in-frames=0 resize-allowed=true threads=8 dropframe-threshold=30 end-usage=vbr cpu-used=4",
        # VP9
        "msdkvp9enc": " rate-control=vbr target-percentage=90",
        "vaapivp9enc": " rate-control=vbr target-percentage=90",
        "vp9enc": " deadline=1 error-resilient=3 lag-in-frames=0 resize-allowed=true threads=8 dropframe-threshold=30 end-usage=vbr cpu-used=4",
    }.get(f"{codec}enc", "")
    if codec == "opus":
        encode_args += " audio-type=voice"
        if codec == "opus" and "useinbandfec=1" in re.search(
                f"a=fmtp:{codec_id} (.*)", sdp
        ).group(1):
            encode_args += " inband-fec=true"
    codec_id, freq, channels = re.search(
        f"a=rtpmap:(\d+) {codec}/(\d+)/?(\d+)?", sdp, re.IGNORECASE
    ).groups()
    encode = codecs[codec][0]
    encode_prefix = ""
    encode_args = {
        # H264
        "msdkh264enc": " rate-control=vbr",
        "vaapih264enc": " rate-control=vbr",
        "x264enc": " byte-stream=1 speed-preset=ultrafast tune=zerolatency bframes=0 cabac=false dct8x8=false",
        # VP8
        "vaapivp8enc": " rate-control=vbr target-percentage=90",
        "msdkvp8enc": " rate-control=vbr target-percentage=90",
        "vp8enc": " deadline=1 error-resilient=3 lag-in-frames=0 resize-allowed=true threads=8 dropframe-threshold=30 end-usage=vbr cpu-used=4",
        # VP9
        "msdkvp9enc": " rate-control=vbr target-percentage=90",
        "vaapivp9enc": " rate-control=vbr target-percentage=90",
        "vp9enc": " deadline=1 error-resilient=3 lag-in-frames=0 resize-allowed=true threads=8 dropframe-threshold=30 end-usage=vbr cpu-used=4",
    }.get(f"{codec}enc", "")
    if codec == "opus":
        encode_args += " audio-type=voice"
        if codec == "opus" and "useinbandfec=1" in re.search(
                f"a=fmtp:{codec_id} (.*)", sdp
        ).group(1):
            encode_args += " inband-fec=true"

    encode_suffix = {
        "h264": " ! capsfilter caps=video/x-h264,profile=constrained-baseline ! h264parse",
        "vp8": " ! capsfilter caps=video/x-vp8,profile=(string)1",
    }.get(codec, "")
    rescale = (
        f" ! audioresample name={base_name}_resample"
        if media == "audio"
        else f" ! videoscale name={base_name}_rescale ! capsfilter name={base_name}_rescale_caps"
    )
    pay = f"rtp{codec}pay pt={codec_id} name={base_name}_rtp_pay"

    return " ! ".join(
        [
            f"{media}convert name={base_name}{rescale}",
            "queue",
            f"{encode_prefix}{encode}{encode_args} name={base_name}_encode{encode_suffix}",
            pay,
        ]
    )


def get_decode_bin_description(media, codec, sdp):
    base_name = "lol"
    codec = codec.lower()
    depay = f"rtp{codec}depay"
    decode = codecs[codec][1]
    codec_id, freq, channels = re.search(
        f"a=rtpmap:(\d+) {codec}/(\d+)/?(\d+)?", sdp, re.IGNORECASE
    ).groups()
    decode_args = ""
    if codec == "opus" and "useinbandfec=1" in re.search(
            f"a=fmtp:{codec_id} (.*)", sdp
    ).group(1):
        decode_args = " use-inband-fec=true"
        # here we skip what dino does for vaapivp9dec, we dont use that, not sure what that does lol
    elif codec in ("vp8", "vp9"):
        decode_args = " threads=8"
    depay_args = " wait-for-keyframe=true" if codec == "vp8" else ""
    resample = " ! audioresample" if media == "audio" else ""
    return " ! ".join(
        [
            "queue",
            f"{depay}{depay_args} name={base_name}_rtp_depay",
            # decode_prefix, decode_suffix are null in dino anyway
            f"{decode}{decode_args} name={base_name}_{codec}_decode",
            f"{media}convert name={base_name}_convert{resample}",
        ]
    )


codecs = {
    # codec: (encoder, decoder)
    "opus": ("opusenc", "opusdec"),
    "speex": ("speexenc", "speexdec"),
    "pcma": ("alawenc", "alawdec"),
    "pcmu": ("mulawenc", "mulawdec"),
    "g722": ("avenc_g722", "avdec_g722"),
    "vp9": ("vp9enc", "vp9dec"),
    "vp8": ("vp8enc", "vp8dec"),
}


def filter_codecs(jingle_node):
    """
    Leaves only the payload types we support.
    """
    for content_node in jingle_node.iterTags("content"):
        desc_node = content_node.getTag("description")
        new_children=[]
        for node in desc_node.kids:
            if node.name=='payload-type':
                codec_name=node['name'].lower()
                if codec_name in codecs or codec_name=='telephone-event':
                    new_children.append(node)
        desc_node.kids=new_children
    return jingle_node
