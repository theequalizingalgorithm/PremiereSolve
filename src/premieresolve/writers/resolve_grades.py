"""Translate a verified Premiere input LUT into a Resolve local correction."""
import base64
from functools import lru_cache
from pathlib import PureWindowsPath
import struct
import xml.etree.ElementTree as ET

from premieresolve.writers.lumetri_defaults import PARAMETERS, SHADER
from premieresolve.writers.resolve_codec import fields


@lru_cache(maxsize=32)
def _shader(data):
    root = ET.fromstring(data)
    guid = root.find('guid')
    lut = root.find('.//LUT')
    if root.tag != 'Lumetri' or guid is None or lut is None:
        raise ValueError('Unrecognized Lumetri shader')
    path = (lut.text or '').strip('"')
    guid.text = lut.text = ''
    for embedded in root.findall('embeddedlut'):
        if embedded.findtext('filename') != path:
            raise ValueError('Conflicting Lumetri LUT references')
        root.remove(embedded)
    return path, ET.canonicalize(ET.tostring(root), strip_text=True)


def _setting(record):
    encoded = record.findtext('StartKeyframeValue') or ''
    return record.findtext('StartKeyframe', '').split(',')[1:2], base64.b64decode(''.join(encoded.split()), validate=True)


@lru_cache(maxsize=1)
def _defaults():
    return {int(record.findtext('ParameterID')): _setting(record)
            for record in map(ET.fromstring, PARAMETERS)}, _shader(SHADER)[1]


def input_lut(effect, *, review_controls=None):
    defaults, template = _defaults()
    paths = set()
    shader_found = False
    label = None
    differences = []
    for parameter in effect.parameters:
        identifier = parameter.parameter_id
        if parameter.keyframes:
            raise ValueError('Animated Lumetri correction')
        if not parameter.raw_native_data:
            raise ValueError('Incomplete Lumetri controls')
        try:
            record = ET.fromstring(parameter.raw_native_data)
            if record.find('StartKeyframeValue') is not None and parameter.binary_value is None:
                raise ValueError('Unresolved Lumetri binary reference')
            setting = (record.findtext('StartKeyframe', '').split(',')[1:2], parameter.binary_value or b'')
            if identifier == 1:
                if setting[1] == b'\xfe\xfe':
                    paths.add('')
                    shader_found = True
                    continue
                path, shader = _shader(setting[1])
                if shader != template:
                    raise ValueError('Unsupported Lumetri shader')
                shader_found = True
                paths.add(path)
            elif identifier == 4:
                if setting[1] and parameter.value is None:
                    raise ValueError('Unreadable Lumetri LUT path')
                if parameter.value:
                    paths.add(parameter.value)
            elif identifier == 95:
                if setting[1] and parameter.value is None:
                    raise ValueError('Unreadable Lumetri LUT name')
                label = parameter.value
            elif identifier not in (98, 129) and defaults.get(identifier) != setting:
                differences.append(identifier)
        except ET.ParseError as exc:
            raise ValueError('Unreadable Lumetri shader') from exc
    if differences:
        if (review_controls is None or not set(differences) <= {7, 8, 119, 120, 121, 122}
                or not {7, 8}.intersection(differences)):
            raise ValueError('Unmapped Lumetri controls')
        review_controls.extend(f'{param.name}: {param.value}' for param in effect.parameters
                               if param.parameter_id in differences and param.parameter_id in (7, 8))
    if len(effect.parameters) != len(defaults) or {param.parameter_id for param in effect.parameters} != defaults.keys():
        raise ValueError('Incomplete Lumetri controls')
    if not shader_found or len(paths) != 1:
        raise ValueError('Conflicting or missing Lumetri shader')
    path = paths.pop()
    if label and PureWindowsPath(path).stem != label:
        raise ValueError('Conflicting Lumetri LUT references')
    if not path:
        return None
    name = PureWindowsPath(path).name
    if not name.lower().endswith('.cube') or any(ord(char) < 32 for char in name) or len(name.encode()) > 4090:
        raise ValueError('Unsupported Lumetri LUT reference')
    return name


def lut_body(name, width, height):
    aspect = struct.pack('<f', 1)
    matrix = struct.pack('<9f', 1, 0, 0, 0, 1, 0, 0, 0, 1)
    geometry = (fields({1: width, 2: height}) + b'\x1d' + aspect + fields({4: width, 5: height})
                + b'\x35' + aspect + fields({7: width, 8: height, 9: 0xffffffff, 15: matrix}))
    mode = fields({1: 2248147104, 2: fields({2: 6})})
    reference = fields({1: 2248147105, 2: fields({5: name.encode()})})
    controls = fields({1: 1, 3: mode}) + fields({3: reference})
    correction = fields({1: 1, 3: 1, 6: fields({2: controls})})
    settings = fields({1: fields({1: 3221225473, 2: fields({2: 2})})})
    def node(kind, parameters):
        return fields({4: 190, 5: 180, 7: 1, 8: kind, 9: parameters, 10: settings, 12: 0})
    serial = fields({1: 1, 2: 1}) + node(44, fields({1: correction, 2: bytes((3, 4, 5, 6, 18))}))
    source = fields({1: 1, 2: 80, 3: fields({1: 1, 2: 64, 3: 1, 4: 1})})
    output = fields({1: 2, 2: 64, 3: fields({1: 2, 2: 64, 3: 2, 4: 1})})
    graph = fields({1: 1, 2: 1, 3: geometry, 7: serial, 9: source, 10: output, 11: 1, 12: 0})
    return b'\x80' + fields({1: graph, 3: node(84, fields({2: b'\x06'}))})
