from pathlib import Path
import struct
import tempfile
import unittest

from premieresolve.desktop import write_diagnostics
from premieresolve.readers.resolve_audio import (
    decode_selector_address, read_audio_info_sample_rate, read_audio_selector_words,
    read_keyed_dictionary,
)


def _keyed(entries: list[tuple[str, tuple[int, object]]]) -> bytes:
    """Encode a keyed dictionary in the native layout the reader decodes."""
    out = bytearray(struct.pack(">II", 1, len(entries)))
    for key, (kind, value) in entries:
        encoded = key.encode("utf-16-be")
        out += struct.pack(">I", len(encoded)) + encoded + struct.pack(">IB", kind, 0)
        if kind == 12:
            out += struct.pack(">I", len(value)) + value
        elif kind == 3:
            out += struct.pack(">I", value)
        else:
            raise AssertionError(f"test encoder does not support kind {kind}")
    return bytes(out)


def _selector_hex(words: tuple[int, ...], version: int = 2) -> str:
    vector = struct.pack(">II", version, len(words)) + struct.pack(">" + "I" * len(words), *words)
    return _keyed([("ChannelsBA", (12, vector))]).hex()


class ResolveAudioRouteTests(unittest.TestCase):
    def test_selector_words_decode_in_native_order(self) -> None:
        words = (0x20004001, 0x20008001)
        self.assertEqual(read_audio_selector_words(_selector_hex(words)), words)

    def test_selector_rejects_unknown_vector_version_and_truncation(self) -> None:
        with self.assertRaises(ValueError):
            read_audio_selector_words(_selector_hex((0x4001,), version=1))
        truncated = _keyed([("ChannelsBA", (12, struct.pack(">II", 2, 2) + b"\x00" * 4))]).hex()
        with self.assertRaises(ValueError):
            read_audio_selector_words(truncated)
        with self.assertRaises(ValueError):
            read_audio_selector_words("zz")

    def test_selector_addresses_separate_linked_and_group_space(self) -> None:
        self.assertEqual(decode_selector_address(0x20004001), (True, 0, 0))
        self.assertEqual(decode_selector_address(0x20008001), (True, 1, 0))
        self.assertEqual(decode_selector_address(0x4002), (False, 0, 1))
        with self.assertRaises(ValueError):
            decode_selector_address(0x4000)  # local index would be -1

    def test_sample_rate_is_read_from_native_track_metadata(self) -> None:
        tracks = _keyed([("0", (12, _keyed([("SampleRate", (3, 48000)), ("NumChannels", (3, 1))])))])
        self.assertEqual(read_audio_info_sample_rate(tracks.hex()), 48000)

    def test_conflicting_or_missing_sample_rates_are_rejected(self) -> None:
        conflicting = _keyed([
            ("0", (12, _keyed([("SampleRate", (3, 48000))]))),
            ("1", (12, _keyed([("SampleRate", (3, 44100))]))),
        ])
        with self.assertRaises(ValueError):
            read_audio_info_sample_rate(conflicting.hex())
        missing = _keyed([("0", (12, _keyed([("NumChannels", (3, 1))])))])
        with self.assertRaises(ValueError):
            read_audio_info_sample_rate(missing.hex())

    def test_keyed_dictionary_round_trips_nested_bytes(self) -> None:
        data = _keyed([("ChannelsBA", (12, b"\x01\x02"))])
        self.assertEqual(read_keyed_dictionary(data), {"ChannelsBA": b"\x01\x02"})


class DiagnosticsTests(unittest.TestCase):
    def test_error_report_is_written_without_the_input_folder(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as directory:
            with mock.patch("premieresolve.desktop.diagnostics_directory", return_value=Path(directory)):
                path = write_diagnostics("export to Experimental PRPROJ", Path("/private/Edit/George.drp"),
                                         "ValueError: example failure")
            self.assertIsNotNone(path)
            text = path.read_text(encoding="utf-8")
        self.assertIn("Input file: George.drp", text)
        self.assertNotIn("/private/Edit", text)
        self.assertIn("Operation: export to Experimental PRPROJ", text)
        self.assertIn("ValueError: example failure", text)
        from premieresolve import __version__
        self.assertIn(f"App version: {__version__}", text)


if __name__ == "__main__":
    unittest.main()
