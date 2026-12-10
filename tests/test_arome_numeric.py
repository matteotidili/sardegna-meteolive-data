"""Tests for quantized, range-addressable numeric AROME frames."""
from __future__ import annotations

import gzip
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from arome_numeric import ENCODINGS, NumericRunWriter, decode_grid, decode_tile, encode_grid, encode_tile


class NumericEncodingTests(unittest.TestCase):
    def test_roundtrip_error_is_bounded_and_missing_is_preserved(self):
        self.assertEqual(len(ENCODINGS), 23)
        cases = {
            "t2m": np.array([[-12.345, 8.127, np.nan]], dtype=np.float32),
            "wind10": np.array([[0.0, 3.141, np.nan]], dtype=np.float32),
            "cloud_total": np.array([[0.0, 58.37, 100.0, np.nan]], dtype=np.float32),
            "cape": np.array([[0.0, 1214.26, np.nan]], dtype=np.float32),
            "rain_1h": np.array([[0.0, 3.147, np.nan]], dtype=np.float32),
        }
        for key, values in cases.items():
            with self.subTest(key=key):
                encoded = encode_grid(key, values)
                decoded = decode_grid(key, encoded, values.shape)
                valid = np.isfinite(values)
                error = np.abs(decoded[valid] - values[valid])
                self.assertLessEqual(float(error.max()), ENCODINGS[key]["scale"] / 2 + 1e-4)
                self.assertTrue(np.isnan(decoded.flat[-1]))

    def test_phase_is_lossless_and_out_of_range_data_is_rejected(self):
        phase = np.array([[0.0, 1.0, 2.0, 3.0, 4.0, np.nan]], dtype=np.float32)
        np.testing.assert_equal(decode_grid("precip_phase", encode_grid("precip_phase", phase), phase.shape), phase)
        with self.assertRaisesRegex(ValueError, "fixed encoding range"):
            encode_grid("gust10", np.array([[700.0]], dtype=np.float32))

    def test_tiled_predictor_roundtrip_preserves_native_cells_and_mask(self):
        source = np.array([[-12.34, -12.33, np.nan, -12.37],
                           [-12.11, -12.10, -12.08, np.nan]], dtype=np.float32)
        raw = encode_tile("t2m", source)
        self.assertEqual(raw[0], 2)
        codes = decode_tile(raw, source.shape, "t2m")
        decoded = decode_grid("t2m", codes.astype("<u2").tobytes(), source.shape)
        valid = np.isfinite(source)
        self.assertLessEqual(float(np.nanmax(np.abs(decoded[valid] - source[valid]))), 0.0051)
        self.assertTrue(np.isnan(decoded[0, 2]))

    def test_outside_model_coverage_tile_is_valid_all_missing_data(self):
        for key in ("t2m", "precip_phase"):
            raw = encode_tile(key, np.full((3, 5), np.nan, dtype=np.float32))
            codes = decode_tile(raw, (3, 5), key)
            sentinel = ENCODINGS[key]["missing"]
            self.assertTrue(np.all(codes == sentinel))

    def test_wind_direction_uses_short_path_across_north(self):
        source = np.array([[359.98, 0.02, 0.06, 359.95, np.nan]], dtype=np.float32)
        codes = decode_tile(encode_tile("winddir10", source), source.shape, "winddir10")
        decoded = decode_grid("winddir10", codes.astype("<u2").tobytes(), source.shape)
        np.testing.assert_allclose(decoded[0, :4], source[0, :4], atol=0.0051)
        self.assertTrue(np.isnan(decoded[0, 4]))

    def test_large_native_gradients_are_preserved_without_delta_overflow(self):
        source = np.array([[0.0, 5000.0]], dtype=np.float32)
        raw = encode_tile("cape", source)
        self.assertEqual(raw[0], 4)
        codes = decode_tile(raw, source.shape, "cape")
        decoded = decode_grid("cape", codes.astype("<u2").tobytes(), source.shape)
        np.testing.assert_allclose(decoded, source, atol=0.051)

    def test_each_lead_is_an_independent_range_readable_gzip_member(self):
        grid = np.arange(6, dtype=np.float32).reshape(2, 3)
        t2m_grid = -100 + grid * ENCODINGS["t2m"]["scale"]
        with tempfile.TemporaryDirectory() as tmp:
            writer = NumericRunWriter(Path(tmp), "2026-12-01T15:00:00Z")
            try:
                for key, spec in ENCODINGS.items():
                    base = float(spec["offset"])
                    values = base + grid * float(spec["scale"])
                    if key == "precip_phase":
                        values = np.array([[0, 1, 2], [3, 4, np.nan]], dtype=np.float32)
                    for lead in range(1, 52):
                        writer.add(key, values, lead)
                manifest = writer.finish("https://example.test/release", {
                    "west": 8.0, "east": 8.02, "north": 42.0, "south": 41.99,
                    "step_degrees": 0.01, "width": 3, "height": 2,
                })
            finally:
                writer.close()
            item = manifest["t2m"]
            index_path = Path(tmp) / item["index_url"].rsplit("/", 1)[-1]
            import json
            index = json.loads(index_path.read_text(encoding="utf-8"))
            row = index["frames"][36]["tiles"][0]
            path = Path(tmp) / item["url"].rsplit("/", 1)[-1]
            with path.open("rb") as handle:
                handle.seek(row["offset"])
                block = handle.read(row["compressed_bytes"])
            raw = gzip.decompress(block)
            codes = decode_tile(raw, (row["height"], row["width"]), "t2m")
            decoded = decode_grid("t2m", codes.astype("<u2").tobytes(), grid.shape)
            self.assertAlmostEqual(float(decoded[1, 2]), float(t2m_grid[1, 2]), places=2)
            self.assertEqual(index["frames"][36]["lead_hours"], 37)

    def test_partial_run_writes_an_independent_immutable_shard(self):
        grid = np.arange(6, dtype=np.float32).reshape(2, 3)
        with tempfile.TemporaryDirectory() as tmp:
            writer = NumericRunWriter(Path(tmp), "2026-12-03T12:00:00Z", "h01-02")
            try:
                for key, spec in ENCODINGS.items():
                    values = float(spec["offset"]) + grid * float(spec["scale"])
                    if key == "precip_phase": values = np.array([[0, 1, 2], [3, 4, np.nan]], dtype=np.float32)
                    writer.add(key, values, 1)
                    writer.add(key, values + (float(spec["scale"]) if key != "precip_phase" else 0), 2)
                fields = writer.finish("https://example.test/arome-numeric-20261203T120000Z-h01-02", {
                    "west": 8.0, "east": 8.02, "north": 42.0, "south": 41.99,
                    "step_degrees": 0.01, "width": 3, "height": 2,
                }, [1, 2])
            finally:
                writer.close()
            self.assertTrue(fields["t2m"]["url"].endswith("arome-t2m-20261203T120000Z-h01-02.pack"))
            self.assertEqual([frame["lead_hours"] for frame in fields["t2m"]["frames"]], [1, 2])
            bad = NumericRunWriter(Path(tmp) / "bad", "2026-12-03T12:00:00Z", "h01")
            bad.add("t2m", grid, 1)
            with self.assertRaisesRegex(ValueError, "expected leads"):
                # A manifest cannot claim a lead missing from its immutable shard.
                bad.finish("https://example.test", {}, [1, 2])
            bad.close()


if __name__ == "__main__":
    unittest.main()
