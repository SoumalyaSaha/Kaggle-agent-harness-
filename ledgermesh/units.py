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

"""Deterministic engineering unit registry and conversion.

Standard-library only. Units are parsed from strings such as ``ft``,
``kip/ft``, ``kPa``, ``Btu/h``, ``kg/m3`` or ``m/s^2`` and converted through
SI. Dimensions are exponent dicts over base keys ``L`` (length), ``M``
(mass), ``T`` (time), ``I`` (current), ``K`` (temperature), ``A`` (angle)
and per-currency keys such as ``$USD`` (currencies never convert into each
other). Temperature scales (degC, degF) are affine: they convert only as
single units, never inside compounds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Base dimension keys.
L, M, T, I, TEMP, ANG = "L", "M", "T", "I", "K", "A"


class UnitError(ValueError):
    """Raised for unknown units or incompatible dimensions."""


@dataclass(frozen=True)
class UnitSpec:
    """A parsed unit: SI factor, dimension exponents, affine offset."""

    factor: float  # multiply by this (plus offset) to reach SI
    dims: dict[str, int]  # dimension -> exponent (zeros removed)
    offset: float = 0.0  # SI value = value * factor + offset

    @property
    def affine(self) -> bool:
        return self.offset != 0.0


# name -> (factor to SI, dims, offset). Factors are exact definitions where
# they exist (international inch/foot/pound, US gallon, IT Btu).
_REGISTRY: dict[str, tuple[float, dict[str, int], float]] = {
    # length (SI: m)
    "m": (1.0, {L: 1}, 0.0), "mm": (1e-3, {L: 1}, 0.0),
    "cm": (0.01, {L: 1}, 0.0), "km": (1e3, {L: 1}, 0.0),
    "um": (1e-6, {L: 1}, 0.0), "nm": (1e-9, {L: 1}, 0.0),
    "in": (0.0254, {L: 1}, 0.0), "ft": (0.3048, {L: 1}, 0.0),
    "yd": (0.9144, {L: 1}, 0.0), "mi": (1609.344, {L: 1}, 0.0),
    "nmi": (1852.0, {L: 1}, 0.0),
    # area (SI: m^2)
    "m2": (1.0, {L: 2}, 0.0), "mm2": (1e-6, {L: 2}, 0.0),
    "cm2": (1e-4, {L: 2}, 0.0), "km2": (1e6, {L: 2}, 0.0),
    "in2": (0.00064516, {L: 2}, 0.0), "ft2": (0.09290304, {L: 2}, 0.0),
    "acre": (4046.8564224, {L: 2}, 0.0), "ha": (1e4, {L: 2}, 0.0),
    # volume (SI: m^3)
    "m3": (1.0, {L: 3}, 0.0), "cm3": (1e-6, {L: 3}, 0.0),
    "mm3": (1e-9, {L: 3}, 0.0), "in3": (1.6387064e-05, {L: 3}, 0.0),
    "ft3": (0.028316846592, {L: 3}, 0.0), "L": (1e-3, {L: 3}, 0.0),
    "mL": (1e-6, {L: 3}, 0.0), "gal": (0.003785411784, {L: 3}, 0.0),
    # mass (SI: kg)
    "kg": (1.0, {M: 1}, 0.0), "g": (1e-3, {M: 1}, 0.0),
    "mg": (1e-6, {M: 1}, 0.0), "t": (1e3, {M: 1}, 0.0),
    "lb": (0.45359237, {M: 1}, 0.0), "oz": (0.028349523125, {M: 1}, 0.0),
    # force (SI: N)
    "N": (1.0, {M: 1, L: 1, T: -2}, 0.0),
    "kN": (1e3, {M: 1, L: 1, T: -2}, 0.0),
    "MN": (1e6, {M: 1, L: 1, T: -2}, 0.0),
    "lbf": (4.4482216152605, {M: 1, L: 1, T: -2}, 0.0),
    "kip": (4448.2216152605, {M: 1, L: 1, T: -2}, 0.0),
    "kgf": (9.80665, {M: 1, L: 1, T: -2}, 0.0),
    "dyn": (1e-5, {M: 1, L: 1, T: -2}, 0.0),
    # pressure / stress (SI: Pa = N/m^2)
    "Pa": (1.0, {M: 1, L: -1, T: -2}, 0.0),
    "kPa": (1e3, {M: 1, L: -1, T: -2}, 0.0),
    "MPa": (1e6, {M: 1, L: -1, T: -2}, 0.0),
    "GPa": (1e9, {M: 1, L: -1, T: -2}, 0.0),
    "psi": (6894.757293168361, {M: 1, L: -1, T: -2}, 0.0),
    "psf": (47.88025898033584, {M: 1, L: -1, T: -2}, 0.0),
    "ksf": (47880.25898033584, {M: 1, L: -1, T: -2}, 0.0),
    "bar": (1e5, {M: 1, L: -1, T: -2}, 0.0),
    "atm": (101325.0, {M: 1, L: -1, T: -2}, 0.0),
    "torr": (101325.0 / 760.0, {M: 1, L: -1, T: -2}, 0.0),
    # energy (SI: J)
    "J": (1.0, {M: 1, L: 2, T: -2}, 0.0),
    "kJ": (1e3, {M: 1, L: 2, T: -2}, 0.0),
    "MJ": (1e6, {M: 1, L: 2, T: -2}, 0.0),
    "GJ": (1e9, {M: 1, L: 2, T: -2}, 0.0),
    "cal": (4.184, {M: 1, L: 2, T: -2}, 0.0),
    "kcal": (4184.0, {M: 1, L: 2, T: -2}, 0.0),
    "Btu": (1055.05585262, {M: 1, L: 2, T: -2}, 0.0),
    "kWh": (3.6e6, {M: 1, L: 2, T: -2}, 0.0),
    # power (SI: W)
    "W": (1.0, {M: 1, L: 2, T: -3}, 0.0),
    "kW": (1e3, {M: 1, L: 2, T: -3}, 0.0),
    "MW": (1e6, {M: 1, L: 2, T: -3}, 0.0),
    "GW": (1e9, {M: 1, L: 2, T: -3}, 0.0),
    "hp": (745.6998715822702, {M: 1, L: 2, T: -3}, 0.0),
    # temperature (SI: K). K = value*factor + offset.
    "K": (1.0, {TEMP: 1}, 0.0),
    "degC": (1.0, {TEMP: 1}, 273.15),
    "degF": (5.0 / 9.0, {TEMP: 1}, 255.3722222222222),
    # angle (SI: rad). Kept as its own dimension so deg/rad confusion fails.
    "rad": (1.0, {ANG: 1}, 0.0),
    "deg": (0.017453292519943295, {ANG: 1}, 0.0),
    "rev": (6.283185307179586, {ANG: 1}, 0.0),
    # time (SI: s)
    "s": (1.0, {T: 1}, 0.0), "ms": (1e-3, {T: 1}, 0.0),
    "min": (60.0, {T: 1}, 0.0), "h": (3600.0, {T: 1}, 0.0),
    "day": (86400.0, {T: 1}, 0.0), "yr": (31557600.0, {T: 1}, 0.0),
    # electric
    "A": (1.0, {I: 1}, 0.0), "mA": (1e-3, {I: 1}, 0.0),
    "V": (1.0, {M: 1, L: 2, T: -3, I: -1}, 0.0),
    "kV": (1e3, {M: 1, L: 2, T: -3, I: -1}, 0.0),
    "ohm": (1.0, {M: 1, L: 2, T: -3, I: -2}, 0.0),
    "Hz": (1.0, {T: -1}, 0.0), "kHz": (1e3, {T: -1}, 0.0),
    "rpm": (6.283185307179586 / 60.0, {ANG: 1, T: -1}, 0.0),
    # dimensionless
    "1": (1.0, {}, 0.0), "ratio": (1.0, {}, 0.0),
    "percent": (0.01, {}, 0.0), "pct": (0.01, {}, 0.0),
    "ppm": (1e-6, {}, 0.0),
    # currency: each code its own dimension, never convertible across codes
    "USD": (1.0, {"$USD": 1}, 0.0), "EUR": (1.0, {"$EUR": 1}, 0.0),
    "GBP": (1.0, {"$GBP": 1}, 0.0),
}

_ALIASES: dict[str, str] = {
    "": "1", "one": "1", "dimensionless": "1",
    "inch": "in", "inches": "in", '"': "in", "in.": "in",
    "foot": "ft", "feet": "ft", "'": "ft", "ft.": "ft",
    "meter": "m", "metre": "m", "meters": "m", "metres": "m",
    "millimeter": "mm", "millimetre": "mm", "centimeter": "cm",
    "centimetre": "cm", "kilometer": "km", "kilometre": "km",
    "yard": "yd", "yards": "yd", "mile": "mi", "miles": "mi",
    "sqft": "ft2", "sq_ft": "ft2", "sqft.": "ft2", "sf": "ft2",
    "sqm": "m2", "sq_m": "m2", "square_feet": "ft2",
    "liter": "L", "litre": "L", "liters": "L", "litres": "L",
    "ml": "mL", "cc": "cm3", "gallon": "gal", "gallons": "gal",
    "kilogram": "kg", "gram": "g", "pound": "lb", "pounds": "lb",
    "lbs": "lb", "ounce": "oz", "ounces": "oz", "tonne": "t",
    "tonnes": "t", "kips": "kip",
    "newton": "N", "newtons": "N", "poundforce": "lbf",
    "pascal": "Pa", "pascals": "Pa", "kilopascal": "kPa",
    "megapascal": "MPa", "gigapascal": "GPa",
    "joule": "J", "joules": "J", "kilojoule": "kJ",
    "calorie": "cal", "calories": "cal", "btu": "Btu",
    "watt": "W", "watts": "W", "kilowatt": "kW", "megawatt": "MW",
    "horsepower": "hp", "celsius": "degC", "fahrenheit": "degF",
    "kelvin": "K", "c": "degC", "f": "degF",
    "radian": "rad", "radians": "rad", "degree": "deg",
    "degrees": "deg", "turn": "rev", "turns": "rev",
    "second": "s", "seconds": "s", "sec": "s", "secs": "s",
    "minute": "min", "minutes": "min", "mins": "min",
    "hour": "h", "hours": "h", "hr": "h", "hrs": "h",
    "days": "day", "year": "yr", "years": "yr",
    "amp": "A", "amps": "A", "ampere": "A", "amperes": "A",
    "volt": "V", "volts": "V", "kilovolt": "kV",
    "ohms": "ohm", "hertz": "Hz",
    "$": "USD", "dollar": "USD", "dollars": "USD", "usd": "USD",
    "eur": "EUR", "gbp": "GBP", "euro": "EUR", "euros": "EUR",
    "%": "percent",
}

_LOWER: dict[str, str] = {}
for _name in _REGISTRY:
    _LOWER.setdefault(_name.lower(), _name)
for _alias, _target in _ALIASES.items():
    _LOWER.setdefault(_alias.lower(), _target)


def _normalize(text: str) -> str:
    """Normalizes unicode decorations in a unit string to ASCII form."""
    out = (
        text.replace("²", "^2").replace("³", "^3")
        .replace("µ", "u").replace("μ", "u")
        .replace("Ω", "ohm").replace("Ω", "ohm")
        .replace("·", "*").replace("×", "*")
        .replace("−", "-").replace("–", "-")
        .replace("\u00a0", " ").strip()
    )
    if "°" in out:
        out = out.replace("°C", "degC").replace("°F", "degF")
        out = out.replace("°c", "degC").replace("°f", "degF")
        out = out.replace("°", "deg")
    return re.sub(r"\s+", "", out)


def _lookup(token: str) -> tuple[float, dict[str, int], float]:
    """Looks up one atomic unit token (no operators) in the registry."""
    if token in _REGISTRY:
        return _REGISTRY[token]
    alias = _ALIASES.get(token) or _ALIASES.get(token.lower())
    if alias is not None and alias in _REGISTRY:
        return _REGISTRY[alias]
    lowered = _LOWER.get(token.lower())
    if lowered is not None and lowered in _REGISTRY:
        return _REGISTRY[lowered]
    # e.g. "FT2" already handled; fallback: trailing exponent digit, "ft2"
    m = re.fullmatch(r"([A-Za-z]+)([0-9])", token)
    if m and m.group(1) in _REGISTRY:
        factor, dims, offset = _REGISTRY[m.group(1)]
        if offset:
            raise UnitError(f"unit {token!r}: affine units take no exponent")
        power = int(m.group(2))
        return factor**power, {k: v * power for k, v in dims.items()}, 0.0
    raise UnitError(
        f"unknown unit {token!r}; known units include: "
        + ", ".join(sorted(_REGISTRY)[:24]) + ", ..."
    )


def parse_unit(text: str) -> UnitSpec:
    """Parses a (possibly compound) unit string into a UnitSpec.

    Supports ``*`` and ``/`` separators and ``^n`` exponents, e.g.
    ``kip/ft``, ``kg/m3``, ``Btu/h``, ``m/s^2``, ``ft^2``. Affine
    temperature units may only appear alone with exponent 1.

    Raises:
        UnitError: If the unit is unknown or malformed.
    """
    if text is None:
        raise UnitError("unit is None")
    norm = _normalize(str(text))
    if norm == "":
        norm = "1"
    if norm in ("degC", "degF") or norm.lower() in ("degc", "degf"):
        factor, dims, offset = _lookup(
            "degC" if norm.lower() == "degc" else "degF"
        )
        return UnitSpec(factor, dict(dims), offset)
    factor, dims, offset_signs = 1.0, {}, []
    # Split into numerator / denominator groups on '/'.
    groups = norm.split("/")
    for gi, group in enumerate(groups):
        sign = 1 if gi == 0 else -1
        if group == "":
            raise UnitError(f"malformed unit {text!r}")
        for part in group.split("*"):
            if part == "":
                if group.count("*") == 0:
                    continue
                raise UnitError(f"malformed unit {text!r}")
            if "^" in part:
                base, _, exp_text = part.partition("^")
                try:
                    exp = int(exp_text)
                except ValueError:
                    raise UnitError(
                        f"bad exponent in unit {text!r}"
                    ) from None
            else:
                base, exp = part, 1
            f, d, off = _lookup(base) if base else _lookup("1")
            if off:
                if exp != 1 or len(groups) > 1 or group.count("*") > 0:
                    raise UnitError(
                        f"unit {text!r}: temperature scales cannot be"
                        " compounded"
                    )
                offset_signs.append((f, d, off))
                continue
            e = sign * exp
            factor *= f**e
            for k, v in d.items():
                dims[k] = dims.get(k, 0) + v * e
    if offset_signs:
        if len(offset_signs) == 1 and not dims:
            f, d, off = offset_signs[0]
            return UnitSpec(f, dict(d), off)
        raise UnitError(f"unit {text!r}: temperature scales stand alone")
    dims = {k: v for k, v in dims.items() if v != 0}
    return UnitSpec(factor, dims, 0.0)


def dimension_of(text: str) -> dict[str, int]:
    """Returns the dimension exponents of a unit string."""
    return dict(parse_unit(text).dims)


def canonical(value: float, unit: str) -> float:
    """Converts `value` in `unit` to its SI value."""
    spec = parse_unit(unit)
    return float(value) * spec.factor + spec.offset


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Converts `value` from `from_unit` to `to_unit` via SI.

    Raises:
        UnitError: If either unit is unknown or dimensions differ
            (including different currencies).
    """
    src, dst = parse_unit(from_unit), parse_unit(to_unit)
    if src.dims != dst.dims:
        raise UnitError(
            f"cannot convert {from_unit!r} ({src.dims}) to"
            f" {to_unit!r} ({dst.dims}): dimensions differ"
        )
    si = float(value) * src.factor + src.offset
    return (si - dst.offset) / dst.factor


def relative_spread(values: list[float]) -> float:
    """Returns (max-min)/max(|mean|, tiny) for a list of canonical values."""
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    scale = max(abs(mean), 1e-300)
    return (max(values) - min(values)) / scale


def close(a: float, b: float, rel_tol: float = 1e-3,
          abs_tol: float = 1e-12) -> bool:
    """Returns True if canonical values `a` and `b` agree within tolerance."""
    return abs(a - b) <= abs_tol + rel_tol * max(abs(a), abs(b))
