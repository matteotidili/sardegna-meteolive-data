"""Regressioni: nuovi prodotti AROME e coerenza cromatica dei raster."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from arome_parameters import PARAMETERS, Renderer, SCALES, STOPS, palette_image, _mask_grib_missing_values
from update_arome_hd import PALETTE


class AromeExtendedTests(unittest.TestCase):
    def test_full_surface_catalog(self):
        expected = ("t2m", "tminrun", "tmaxrun", "windchill", "humidex", "td2m", "rh2m", "cape", "rain_1h", "precip_phase", "rain_acc", "snow_1h", "snow_acc", "frozen_acc", "wind10", "gust10", "gustmaxrun", "cloud_layers", "sim_ir")
        self.assertEqual(tuple(PARAMETERS), expected)
        self.assertNotIn("pressure_sfc", PARAMETERS)
        self.assertNotIn("winddir10", PARAMETERS)
        self.assertNotIn("sim_refl", PARAMETERS)
        self.assertEqual(SCALES["precip_total"]["intervals"][-1][1], 500)
        self.assertEqual([x for x, _ in STOPS["temp"]], [-15,-10,-7,-5,-3,-1,0,2,4,6,8,10,15,18,20,25,30,35,37,40,42.5,45,48,50])
        # La precipitazione oraria usa classi discrete LaMMA; il cumulato run
        # usa classi fisse adattate alle 51 ore, non la scala oraria invariata.
        self.assertEqual(tuple(PALETTE[0][0:2]), (0, 0.4))
        self.assertEqual(tuple(PALETTE[-1][0:2]), (300, 350))
        self.assertEqual(PARAMETERS["rain_1h"]["scale"], "precip_lamma_1h")
        self.assertEqual(PARAMETERS["rain_acc"]["scale"], "precip_total")

    def test_generate_all_surface_products_from_three_existing_packages(self):
        a = np.full((2, 3), 1.0, dtype=np.float32)
        sp1 = {"2t": a*293.15, "2r": a*70, "10u": a*4, "10v": a*0,
               "max_10efg": a*6, "max_10nfg": a*3}
        sp2 = {"CAPE_INS": a*500,
               "lcc": a*20, "mcc": a*40, "hcc": a*60,
               "tirf": a*3, "tsnowp": a*1, "tgrp": a*0.5,
               }
        sp3 = {"sim_ir": a*250}
        with tempfile.TemporaryDirectory() as tmp:
            renderer = Renderer(tmp)
            products = renderer.frame(1, sp1, sp2, sp3, None)
            np.testing.assert_allclose(products["rain_1h"], a*4.5)
            self.assertEqual(renderer.frames, 19)
            self.assertEqual(set(renderer.manifest()), set(PARAMETERS))
            for key in PARAMETERS:
                path = Path(tmp) / "products" / key / "h01.webp"
                self.assertTrue(path.is_file(), key)
                with Image.open(path) as image:
                    self.assertEqual(image.size, (3, 2))
                    self.assertEqual(image.mode, "RGBA")
                    actual = np.asarray(image).copy()
                expected_image = np.asarray(palette_image(products[key], PARAMETERS[key]["scale"]))
                np.testing.assert_array_equal(actual, expected_image, err_msg=key)
                if key in ("rain_acc", "rain_1h"):
                    with Image.open(path) as image:
                        self.assertGreater(image.getpixel((1, 0))[3], 0, key)

    def test_cloud_layer_rgb_composite_and_distinct_snow_palette(self):
        image = palette_image((np.array([[100]], dtype=np.float32), np.array([[0]], dtype=np.float32), np.array([[0]], dtype=np.float32)), "cloud_layers")
        r, g, b, alpha = image.getpixel((0, 0))
        self.assertGreater(r, 0)
        self.assertEqual((g, b), (0, 0))
        self.assertGreater(alpha, 0)
        self.assertEqual(SCALES["snow"]["mode"], "discrete")
        self.assertNotEqual(SCALES["snow"]["intervals"], SCALES["precip_total"]["intervals"])

    def test_grib_missing_mask_preserves_pressure_in_pascals(self):
        values = np.array([[98066.2, 9999.0, np.nan]], dtype=np.float32)
        masked = _mask_grib_missing_values(values, 9999.0)
        self.assertAlmostEqual(float(masked[0, 0]), 98066.2, places=1)
        self.assertTrue(np.isnan(masked[0, 1]))
        self.assertTrue(np.isnan(masked[0, 2]))

    def test_palette_marks_no_precipitation_transparent(self):
        p = palette_image(np.array([[0, 0.3, 4]], dtype=np.float32), "precip_lamma_1h")
        self.assertEqual(p.getpixel((0, 0))[3], 0)
        self.assertGreater(p.getpixel((1, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()
