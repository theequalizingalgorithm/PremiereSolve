"""Write an independent Lumetri Input LUT effect for each linked clip instance."""
import base64
from copy import deepcopy
import hashlib
from functools import lru_cache
import uuid
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from premieresolve.writers.lumetri_defaults import PARAMETERS, SHADER


def _binary(element: ET.Element, data: bytes) -> None:
    digest = hashlib.sha256(data).hexdigest()[:24] + f"{len(data) + 12:08x}"
    element.set("BinaryHash", str(uuid.UUID(hex=digest)))
    element.text = base64.b64encode(data).decode("ascii")


@lru_cache(maxsize=1)
def _defaults():
    params = [ET.fromstring(text) for text in PARAMETERS]
    for param in params:
        value = param.find("StartKeyframeValue")
        if value is not None and value.text:
            _binary(value, base64.b64decode(value.text))
    return params


def add_lumetri(builder, components: ET.Element, path: str, effect_id: int) -> None:
    effect = builder.object("VideoFilterComponent")
    builder.ref(components, "Component", effect, Index=str(len(components)))
    component = ET.SubElement(effect, "Component", Version="7")
    params = ET.SubElement(component, "Params", Version="1")
    shader = SHADER.replace("$GUID", str(uuid.uuid4())).replace("$LUT", escape(path))
    values = {"1": shader.encode("utf-8"), "4": (path + "\0").encode("utf-16le"),
              "129": uuid.uuid4().bytes, "98": b"\xfe\xfe"}
    for index, template in enumerate(_defaults()):
        identifier = template.findtext("ParameterID")
        param = ET.SubElement(builder.root, template.tag, **template.attrib, ObjectID=str(builder.next_id))
        builder.next_id += 1
        param.extend(template)
        if identifier in values:
            param[-1] = deepcopy(param[-1])
            _binary(param[-1], values[identifier])
        builder.ref(params, "Param", param, Index=str(index))
    ET.SubElement(component, "ID").text = str(effect_id)
    ET.SubElement(component, "DisplayName").text = "Lumetri Color"
    private = ET.SubElement(effect, "PremiereFilterPrivateData", Encoding="base64",
                            BinaryHash="696a28d1-c569-b942-6236-e3710000008c")
    private.text = ("dG11bAMAAAD/////////////////////AAAAAP//////////AAAAAAAAAAD/////AAAAAAAAAAAAAAAA"
                    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAeOz//3js//947P//AQEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAA=")
    ET.SubElement(effect, "VideoFilterType").text = "2"
    ET.SubElement(effect, "MatchName").text = "AE.ADBE Lumetri"
