# Copyright 2026 LedgerMesh contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tests for ledgermesh.units (registry, parsing, conversion)."""

import math
import unittest

from ledgermesh.units import (
    UnitError, canonical, close, convert, dimension_of, parse_unit,
    relative_spread,
)


class TestAtomicConversions(unittest.TestCase):
    def test_length_imperial_to_si(self):
        self.assertAlmostEqual(convert(12, "in", "ft"), 1.0)
        self.assertAlmostEqual(convert(1, "ft", "m"), 0.3048)
        self.assertAlmostEqual(convert(1000, "mm", "m"), 1.0)
        self.assertAlmostEqual(convert(1, "mi", "km"), 1.609344)

    def test_force(self):
        self.assertAlmostEqual(convert(1, "kip", "lbf"), 1000.0)
        self.assertAlmostEqual(convert(1, "kip", "kN"), 4.4482216152605)
        self.assertAlmostEqual(canonical(1, "kgf"), 9.80665)

    def test_pressure(self):
        self.assertAlmostEqual(convert(1, "psi", "Pa"), 6894.757293168361)
        self.assertAlmostEqual(convert(14.6959, "psi", "kPa"), 101.325, places=3)
        self.assertAlmostEqual(convert(1, "ksf", "psf"), 1000.0)
        self.assertAlmostEqual(convert(1, "atm", "Pa"), 101325.0)

    def test_energy_and_power(self):
        self.assertAlmostEqual(convert(1, "kWh", "J"), 3.6e6)
        self.assertAlmostEqual(convert(1, "Btu", "J"), 1055.05585262)
        self.assertAlmostEqual(convert(1, "hp", "W"), 745.6998715822702)

    def test_temperature_affine(self):
        self.assertAlmostEqual(convert(100, "degC", "K"), 373.15)
        self.assertAlmostEqual(convert(32, "degF", "K"), 273.15)
        self.assertAlmostEqual(convert(212, "degF", "degC"), 100.0)
        self.assertAlmostEqual(convert(-40, "degC", "degF"), -40.0)
        self.assertAlmostEqual(convert(273.15, "K", "degC"), 0.0)

    def test_angle(self):
        self.assertAlmostEqual(convert(180, "deg", "rad"), math.pi)
        self.assertAlmostEqual(convert(1, "rev", "deg"), 360.0)

    def test_area_volume_mass(self):
        self.assertAlmostEqual(convert(1, "acre", "m2"), 4046.8564224)
        self.assertAlmostEqual(convert(1, "ft2", "in2"), 144.0)
        self.assertAlmostEqual(convert(1, "gal", "L"), 3.785411784)
        self.assertAlmostEqual(convert(1, "lb", "kg"), 0.45359237)
        self.assertAlmostEqual(convert(1, "t", "kg"), 1000.0)


class TestCompoundUnits(unittest.TestCase):
    def test_pressure_per_length(self):
        # 1 kip/ft in N/m: 4448.2216152605 / 0.3048
        self.assertAlmostEqual(
            convert(1, "kip/ft", "N/m"), 4448.2216152605 / 0.3048
        )
        self.assertEqual(dimension_of("kip/ft"), dimension_of("N/m"))

    def test_density_and_acceleration(self):
        self.assertAlmostEqual(convert(1, "kg/m3", "g/cm3"), 0.001)
        self.assertAlmostEqual(convert(9.80665, "m/s^2", "ft/s^2"),
                               9.80665 / 0.3048)

    def test_power_per_time_via_btu_per_hour(self):
        self.assertAlmostEqual(
            convert(1, "Btu/h", "W"), 1055.05585262 / 3600.0
        )
        self.assertAlmostEqual(convert(12000, "Btu/h", "kW"),
                               12000 * 1055.05585262 / 3600 / 1000)

    def test_squared_units(self):
        self.assertAlmostEqual(convert(1, "ft^2", "m2"), 0.09290304)
        self.assertAlmostEqual(convert(1, "m2", "ft2"), 1 / 0.09290304)
        self.assertEqual(dimension_of("ft^2"), {"L": 2})

    def test_parse_unicode_superscripts(self):
        self.assertEqual(parse_unit("ft²").dims, {"L": 2})
        self.assertEqual(dimension_of("°C"), {"K": 1})
        self.assertAlmostEqual(convert(25, "°C", "K"), 298.15)


class TestRejections(unittest.TestCase):
    def test_dimension_mismatch(self):
        with self.assertRaises(UnitError):
            convert(1, "m", "kg")
        with self.assertRaises(UnitError):
            convert(1, "deg", "1")  # angle is its own dimension
        with self.assertRaises(UnitError):
            convert(1, "USD", "EUR")  # currencies never convert

    def test_unknown_unit(self):
        with self.assertRaises(UnitError):
            parse_unit("furlongs")
        with self.assertRaises(UnitError):
            canonical(1, "blargs")

    def test_affine_in_compound_rejected(self):
        with self.assertRaises(UnitError):
            parse_unit("degC/s")
        with self.assertRaises(UnitError):
            parse_unit("degF^2")

    def test_aliases(self):
        self.assertAlmostEqual(convert(1, "feet", "inches"), 12.0)
        self.assertAlmostEqual(convert(100, "Celsius", "K"), 373.15)
        self.assertAlmostEqual(convert(1, "sqft", "in2"), 144.0)


class TestHelpers(unittest.TestCase):
    def test_close_and_spread(self):
        self.assertTrue(close(100.0, 100.05, 1e-3))
        self.assertFalse(close(100.0, 101.0, 1e-3))
        self.assertTrue(close(0.0, 1e-13, 1e-3))
        self.assertAlmostEqual(relative_spread([10.0, 12.0]), 2 / 11)
        self.assertEqual(relative_spread([]), 0.0)

    def test_roundtrip(self):
        for value, a, b in [(3.3, "kip", "kN"), (98.6, "degF", "degC"),
                            (2.5, "acre", "ha"), (7, "Btu/h", "W")]:
            back = convert(convert(value, a, b), b, a)
            self.assertAlmostEqual(back, value, places=9)


if __name__ == "__main__":
    unittest.main()
