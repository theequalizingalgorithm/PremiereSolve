"""Portable Resolve 20 project settings, independent of host paths and project IDs."""
from functools import cache
import struct

from premieresolve.writers.resolve_codec import dictionary, fields


_PRIMARIES = {
    'BT.709': (.64, .30, .15, .33, .60, .06),
    'P3': (.68, .265, .15, .32, .69, .06),
    'BT.2020': (.708, .170, .131, .292, .797, .046),
}
_WHITE = {'D65': (.3127, .329), 'D60': (.32168, .33767), 'DCI-white': (.314, .351)}


def _display(identity, peak, gamut, channel, *, white='D65', usage=1, black=0., transfer='pq'):
    suffix = ('', ' (HOME)', ' (CINEMA)')[usage]
    curve = {'pq': 'ST.2084', 'gamma_bt1886': 'BT.1886', 'gamma_dci': 'Gamma2.6'}[transfer]
    show_white = gamut == 'P3' or not usage or identity == 38
    space = f'{gamut}, {white}' if show_white else gamut
    return dict(WP=_WHITE[white], SR='computer', PR=_PRIMARIES[gamut], PB=float(peak),
                NA=f'{peak}-nit, {space}, {curve}, Full{suffix}', MB=black, ID=identity, GM=1.,
                EN=transfer, DS=42., CS='rgb', CH=channel, CF='444', BD=16, AT=usage)


@cache
def display_catalog():
    targets = [_display(1, 100, 'BT.709', 3, black=.005, transfer='gamma_bt1886')]
    for identity, white, channel in ((16, 'D60', 6), (18, 'DCI-white', 1), (21, 'D65', 2)):
        targets.append(_display(identity, 48, 'P3', channel, white=white, usage=2, transfer='gamma_dci'))
    for identity, peak in ((24, 300), (27, 600), (37, 2000), (42, 108), (48, 1000)):
        targets.append(_display(identity, peak, 'P3', 2, usage=2 if peak == 108 else 1))
        if peak != 108:
            targets.append(_display(identity + 1, peak, 'BT.2020', 4))
    masters = []
    for identity, peak, black in ((7, 4000, .005), (20, 1000, .0001), (30, 2000, .0001)):
        masters.append(_display(identity, peak, 'P3', 2, usage=0, black=black))
        masters.append(_display(identity + 1, peak, 'BT.2020', 4, usage=0, black=black))
    return dictionary(TrimAlgorithmVersion=0, TargetDisplayList=targets, MasterDisplayList=masters,
                      AnalysisAlgorithmVersion=0, AlgorithmVersions='0,0')


def _record(version, values):
    payload = fields(values)
    return struct.pack('>II', version, len(payload)) + payload


def project_defaults():
    local = _record(2, {21: 6, 26: 0, 105: 2, 119: b'L1', 121: 1})
    return {8: 14, 28: 256, 29: 192, 36: local, 161: _record(1, {1: 0, 4: 0, 6: 0}),
            203: 14, 204: 0, 221: fields({1: 0xfffffffe, 2: 2}), 223: 2, 226: display_catalog(),
            228: 22, 237: b'', 238: b'', 239: 4, 273: 4, 274: 4, 282: 8, 283: 1, 290: 0,
            291: 0, 300: 4, 304: 0, 309: 2, 311: 1, 312: 1, 313: 1}
