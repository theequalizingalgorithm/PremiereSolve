"""Premiere synthetic Graphic media: one editable Source Text run per cut."""
import base64
import hashlib
import struct
import uuid
import xml.etree.ElementTree as ET

from premieresolve.model import Clip


_MONACO_RUN = bytes.fromhex(
    "0c000000000006000a0004000600000064000000"
    "00005e00180010000c00000000000000"
    "00000000000000000000000000000000"
    "00000000000000000000000000000000"
    "00000000000000000000160000000000"
    "00000000000000000000000000000000"
    "00000000000008000000000017000700"
    "5e00000000000001100000001c000000"
    "2c0000000000010068ffffff6cffffff"
    "70ffffff74ffffff0100000004000000"
    "060000004d6f6e61636f000001000000"
    "0c00000008000e000400080008000000"
    "680000003c0000000000360014000000"
    "00000000000000000000100000000000"
    "00000000000000000000000000000000"
    "00000000000000000c00000008000400"
    "36000000020000000c0000000c000000"
    "00008040f4fffffff8fffffffcffffff0400040004000000"
)


def source_text(text: str) -> bytes:
    encoded = text.encode("utf-8")
    run = _MONACO_RUN + struct.pack("<I", len(encoded)) + encoded + bytes(4 - len(encoded) % 4)
    return struct.pack("<QI", len(run), 0x11223344) + run


def decode_source_text(encoded: str) -> str | None:
    if len(encoded) > 16 * 1024 * 1024:
        return None
    try:
        data = base64.b64decode("".join(encoded.split()), validate=True)
        if not data.startswith(_MONACO_RUN, 12):
            return None
        offset = 12 + len(_MONACO_RUN)
        length, = struct.unpack_from("<I", data, offset)
        text = data[offset + 4:offset + 4 + length].decode("utf-8")
        return text if source_text(text) == data else None
    except (ValueError, struct.error):
        return None


def add_graphic(builder, components: ET.Element, clip: Clip) -> None:
    text = clip.title_text
    assert text
    effect = builder.object("VideoFilterComponent")
    builder.ref(components, "Component", effect, Index=str(len(components)))
    component = ET.SubElement(effect, "Component", Version="7")
    params = ET.SubElement(component, "Params", Version="1")
    source = builder.object("ArbVideoComponentParam")
    builder.ref(params, "Param", source, Index="0")
    ET.SubElement(source, "ParameterID").text = "1"
    ET.SubElement(source, "ParameterControlType").text = "9"
    ET.SubElement(source, "Name").text = "Source Text"
    ET.SubElement(source, "StartKeyframePosition").text = "-91445760000000000"
    data = source_text(text)
    digest = hashlib.sha256(data).hexdigest()[:24] + f"{len(data) + 12:08x}"
    value = ET.SubElement(source, "StartKeyframeValue", Encoding="base64", BinaryHash=str(uuid.UUID(hex=digest)))
    value.text = base64.b64encode(data).decode("ascii")
    width, height = builder.frame_size
    lines = text.splitlines()
    columns = max(1, max(map(len, lines), default=1))
    size = min(clip.title_size or height / 18, width * 0.94 / (columns * 0.6))
    horizontal, vertical = clip.title_center
    position = f"{horizontal - columns * size * 0.3 / width}:{vertical + (0.35 - (len(lines)-1)*0.6) * size / height}"
    cursor = len(text.encode("utf-16-le")) // 2
    controls = (
        ("Transform", "false"), ("Position", position), ("Scale", size), ("Horizontal Scale", 100),
        (" ", "true"), ("Rotation", 0), ("Opacity", 100), ("Anchor Point", "0:0"), (None, "false"),
        (" ", 0), (" ", 0), ("start", cursor), ("end", cursor), (" ", "false"), (" ", "false"),
        (" ", "false"), (" ", "false"), ("Parent Width", 0), ("Parent Height", 0), ("Parent Rotation", 0),
        (" ", "false"),
    )
    limits = {4: 4000, 5: 4000, 7: 32767, 8: 100, 11: 32768, 12: 32768,
              13: 1000000000, 14: 1000000000, 19: 20000, 20: 20000, 21: 32767}
    for identifier, (name, default) in enumerate(controls, 2):
        point = identifier in (3, 9)
        param = builder.object("PointComponentParam" if point else "VideoComponentParam")
        builder.ref(params, "Param", param, Index=str(identifier - 1))
        if default in ("true", "false"):
            param.set("ClassID", "cc12343e-f113-4d3b-ae05-b287db77d461")
        elif 11 <= identifier <= 14:
            param.set("ClassID", "a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542")
        ET.SubElement(param, "ParameterID").text = str(identifier)
        control = {2: 11, 7: 3, 10: 12, 21: 3}.get(identifier)
        if control:
            ET.SubElement(param, "ParameterControlType").text = str(control)
        if name:
            ET.SubElement(param, "Name").text = name
        suffix = ",5,4,0,0,0,0" if point else ""
        ET.SubElement(param, "StartKeyframe").text = f"-91445760000000000,{default},0,0,0,0,0,0{suffix}"
        if identifier in (2, 10):
            ET.SubElement(param, "UpperBound").text = "false"
        if identifier in limits:
            ET.SubElement(param, "UpperBound").text = str(limits[identifier])
            ET.SubElement(param, "LowerBound").text = str({7: -32768, 21: -32768, 13: -100, 14: -100}.get(identifier, 0))
    ET.SubElement(component, "ID").text = "4"
    ET.SubElement(component, "DisplayName").text = "Text"
    ET.SubElement(component, "InstanceName").text = text.splitlines()[0][:100]
    ET.SubElement(effect, "PremiereFilterPrivateData", Encoding="base64",
                  BinaryHash="c40c6399-6b26-8c2c-feaf-d01b0000000d").text = "AA=="
    ET.SubElement(effect, "VideoFilterType").text = "2"
    ET.SubElement(effect, "MatchName").text = "AE.ADBE Text"
