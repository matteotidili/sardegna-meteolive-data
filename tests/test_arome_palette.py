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
import update_arome_hd as updater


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

    def test_all_nineteen_manifest_products_expose_the_renderer_scale_and_provenance(self):
        renderer = palettes.Renderer(".")
        manifest = renderer.manifest()
        self.assertEqual(len(manifest), 19)
        self.assertEqual(palettes.PALETTE_VERSION, "2026.12.11.2")
        for key, product in manifest.items():
            with self.subTest(parameter=key):
                scale = palettes.SCALES[product["scale"]]
                self.assertEqual(product["mode"], scale["mode"])
                self.assertEqual(product["classes"], scale.get("intervals", []))
                self.assertEqual(product["stops"], scale.get("stops", []))
                self.assertEqual(product["palette_status"], palettes.PARAMETERS[key]["palette_status"])
                self.assertTrue(product["scale_metadata"].get("palette_source"))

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

    def test_derived_thermal_products_share_t2m_classes_without_false_equivalence(self):
        scale = palettes.SCALES[palettes.PARAMETERS["t2m"]["scale"]]
        for parameter in ("tminrun", "tmaxrun", "windchill", "td2m"):
            with self.subTest(parameter=parameter):
                product = palettes.PARAMETERS[parameter]
                self.assertEqual(product["scale"], "temp_derived_lamma")
                self.assertEqual(product["palette_status"], "lamma-adapted")
                derived = palettes.SCALES[product["scale"]]
                self.assertEqual(derived["intervals"], scale["intervals"])
                self.assertEqual(derived["underflow"], scale["underflow"])
                self.assertEqual(derived["overflow"], scale["overflow"])
                manifest = palettes.Renderer(".").manifest()[parameter]
                self.assertEqual(manifest["palette_status"], "lamma-adapted")

    def test_run_precipitation_uses_fixed_adapted_classes_and_transparent_dry_areas(self):
        scale = palettes.SCALES["precip_total"]
        self.assertEqual(scale["mode"], "discrete")
        self.assertEqual(scale["status"], "lamma-adapted")
        self.assertEqual(scale["transparent_below"], 0.1)
        self.assertEqual(palettes.PARAMETERS["rain_acc"]["scale"], "precip_total")
        values = np.asarray([[0.0, 0.099, 0.1, 1, 500, 700]], dtype=np.float32)
        pixels = np.asarray(palettes.palette_image(values, "precip_total"))[0]
        self.assertEqual(int(pixels[0, 3]), 0)
        self.assertEqual(int(pixels[1, 3]), 0)
        self.assertEqual(pixels[2, :3].tolist(), scale["intervals"][0][2])
        self.assertEqual(pixels[3, :3].tolist(), scale["intervals"][1][2])
        self.assertEqual(pixels[4, :3].tolist(), scale["intervals"][-1][2])
        self.assertEqual(pixels[5, :3].tolist(), scale["overflow"])

    def test_snow_scales_are_distinct_water_equivalent_and_frozen_uses_accumulated_scale(self):
        hourly = palettes.SCALES["snow"]
        cumulative = palettes.SCALES["snow_total"]
        self.assertEqual(hourly["mode"], "discrete")
        self.assertEqual(cumulative["mode"], "discrete")
        self.assertNotEqual(hourly["intervals"], cumulative["intervals"])
        self.assertEqual(palettes.PARAMETERS["snow_1h"]["unit"], "mm eq.")
        self.assertEqual(palettes.PARAMETERS["snow_acc"]["unit"], "mm eq.")
        self.assertEqual(palettes.PARAMETERS["frozen_acc"]["scale"], "snow_total")
        self.assertIn("kg m**-2", cumulative["notes"])
        values = np.asarray([[0.05, 0.1, 5, 600]], dtype=np.float32)
        pixels = np.asarray(palettes.palette_image(values, "snow_total"))[0]
        self.assertEqual(int(pixels[0, 3]), 0)
        self.assertEqual(int(pixels[1, 3]), 210)
        self.assertEqual(pixels[2, :3].tolist(), cumulative["intervals"][3][2])
        self.assertEqual(pixels[3, :3].tolist(), cumulative["overflow"])

    def test_palette_update_never_recolors_the_published_complete_cycle(self):
        published = {"run_time": "2026-12-10T18:00:00Z", "palette_version": "2026.12.10.2"}
        same = updater.parse_cycle("2026-12-10T18:00:00Z")
        earlier = updater.parse_cycle("2026-12-10T12:00:00Z")
        newer = updater.parse_cycle("2026-12-11T00:00:00Z")
        self.assertFalse(updater.newer_than_published_complete(same, published))
        self.assertFalse(updater.newer_than_published_complete(earlier, published))
        self.assertTrue(updater.newer_than_published_complete(newer, published))


if __name__ == "__main__":
    unittest.main()
