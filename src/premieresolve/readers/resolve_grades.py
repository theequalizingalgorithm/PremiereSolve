from dataclasses import replace
from pathlib import PureWindowsPath
import re
import xml.etree.ElementTree as ET

from premieresolve.model import Clip
from premieresolve.readers.resolve_markers import _decompress, _fields, _library_decoder


_LUT_PARAMETER = b"\x08\xa1\x81\x80\xb0\x08\x12"


def _lut_names(payload: bytes) -> tuple[str, ...]:
    names = []
    for match in re.finditer(re.escape(_LUT_PARAMETER), payload):
        offset = match.end()
        length = 0
        for shift in (0, 7, 14):
            if offset >= len(payload):
                raise ValueError("truncated LUT parameter")
            byte = payload[offset]
            offset += 1
            length |= (byte & 127) << shift
            if byte < 128:
                break
        if not 0 < length <= 4096 or offset + length > len(payload):
            raise ValueError("invalid LUT parameter length")
        fields = _fields(payload[offset:offset + length])
        if len(fields) != 1 or fields[0][:2] != (5, 2):
            raise ValueError("unknown LUT parameter")
        name = PureWindowsPath(fields[0][2].decode("utf-8")).name
        if not name.lower().endswith(".cube") or any(ord(char) < 32 for char in name):
            raise ValueError("unsupported LUT filename")
        names.append(name)
    return tuple(names)


class GradeReader:
    def __init__(self):
        self.decode = None
        self.failed = 0
        self.unavailable = False

    def read(self, clip: Clip, item: ET.Element) -> Clip:
        table = item.find("pLmVerTable/ListMgt__LmVersionTable")
        if table is None:
            return clip
        active = table.findtext("pActive")
        versions = [record for record in table.iter("ListMgt__LmVersion")
                    if active and record.get("DbId") == active]
        if len(versions) != 1:
            self.failed += 1
            return clip
        version = versions[0]
        if version.findtext("HasCorrection") != "true":
            return clip
        clip = replace(clip, grade_version=active)
        try:
            body = bytes.fromhex(version.findtext("Body") or "")
            if body.startswith(b"\x81"):
                if self.unavailable:
                    raise ValueError("Zstandard unavailable")
                if self.decode is None:
                    try:
                        import zstandard
                    except ImportError:
                        self.unavailable = True
                        self.decode = _library_decoder()
                        self.unavailable = False
                    else:
                        self.decode = _decompress
                payload = self.decode(body[1:])
            elif body.startswith(b"\x80"):
                payload = body[1:]
            else:
                raise ValueError("unknown grade envelope")
            return replace(clip, lut_names=_lut_names(payload))
        except ValueError:
            self.failed += 1
            return clip
