"""AROME palette contract: exact LaMMA classes, manifest, and lossless rasters."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import eccodes  # noqa: F401
except ImportError:
    sys.modules["eccodes"] = SimpleNamespace(
        codes_grib_new_from_file=None, codes_release=None,
        codes_get=None, codes_get_values=None)
import arome_parameters as palettes


class AromePaletteTests(unittest.TestCase):
    def test_t2m_uses_official_discrete_thresholds_and_exact_rgb(self):
        classes = palettes.SCALES["temp_lamma_2m"]["intervals"]
        samples = [(-15, palettes.SCALES["temp_lamma_2m"]["underflow"]),
                   (-14, palettes.SCALES["temp_lamma_2m"]["underflow"])]
        samples.extend((upper, rgb) for _lower, upper, rgb in classes)
        samples.extend([(45, palettes.SCALES["temp_lamma_2m"]["overflow"])])
        values = np.asarray([[value for value, _rgb in samples] + [np.nan]], dtype=np.float32)
        image = palettes.palette_image(values, "temp_lamma_2m")
        pixels = np.asarray(image)
        for index, (_value, expected) in enumerate(samples):
            with self.subTest(value=samples[index][0]):
                self.assertEqual(pixels[0, index, :3].tolist(), expected)
                self.assertEqual(int(pixels[0, index, 3]), 210)
        self.assertEqual(int(pixels[0, -1, 3]), 0)

    def test_all_verified_lamma_scales_render_discrete_exact_rgb(self):
        expected_keys = {
            "t2m": "temp_lamma_2m", "rh2m": "humidity_lamma_2m",
            "wind10": "wind_lamma_10m", "gust10": "gust_lamma_10m",
            "cape": "cape_lamma", "rain_1h": "precip_lamma_1h",
        }
        for parameter, scale_key in expected_keys.items():
            with self.subTest(parameter=parameter):
                scale = palettes.SCALES[scale_key]
                self.assertEqual(scale["status"], "lamma-verified")
                self.assertEqual(palettes.PARAMETERS[parameter]["scale"], scale_key)
                values = np.asarray([[item[1] for item in scale["intervals"]]], dtype=np.float32)
                actual = np.asarray(palettes.palette_image(values, scale_key))[0]
                wanted = np.asarray([item[2] for item in scale["intervals"]], dtype=np.uint8)
                np.testing.assert_array_equal(actual[:, :3], wanted)
                self.assertTrue(np.all(actual[:, 3] == scale.get("alpha", 210)))

    def test_hourly_precipitation_threshold_and_transparency(self):
        scale = palettes.SCALES["precip_lamma_1h"]
        values = np.asarray([[0.05, 0.1, 0.4, 0.6, 350, 351]], dtype=np.float32)
        pixels = np.asarray(palettes.palette_image(values, "precip_lamma_1h"))[0]
        self.assertEqual(int(pixels[0, 3]), 0)
        self.assertEqual(pixels[1, :3].tolist(), scale["intervals"][0][2])
        self.assertEqual(pixels[2, :3].tolist(), scale["intervals"][0][2])
        self.assertEqual(pixels[3, :3].tolist(), scale["intervals"][1][2])
        self.assertEqual(pixels[4, :3].tolist(), scale["intervals"][-1][2])
        self.assertEqual(pixels[5, :3].tolist(), scale["overflow"])

    def test_manifest_palette_is_identical_to_renderer_configuration(self):
        entry = palettes.Renderer(".").manifest()["t2m"]
        scale = palettes.SCALES["temp_lamma_2m"]
        self.assertEqual(entry["mode"], "discrete")
        self.assertEqual(entry["classes"], scale["intervals"])
        self.assertEqual(entry["underflow_color"], scale["underflow"])
        self.assertEqual(entry["overflow_color"], scale["overflow"])
        self.assertEqual(entry["palette_status"], "lamma-verified")

    def test_written_webp_keeps_palette_bytes_without_lossy_shift(self):
        values = np.asarray([[-14, -12, 44, 45]], dtype=np.float32)
        with tempfile.TemporaryDirectory() as directory:
            renderer = palettes.Renderer(directory, "synthetic")
            renderer.write("t2m", values, 1)
            path = Path(directory) / "runs/synthetic/products/t2m/h01.webp"
            with Image.open(path) as actual:
                self.assertEqual(actual.format, "WEBP")
                self.assertEqual(actual.mode, "RGBA")
                pixels = np.asarray(actual)
        expected = np.asarray(palettes.palette_image(values, "temp_lamma_2m"))
        np.testing.assert_array_equal(pixels, expected)


if __name__ == "__main__":
    unittest.main()
