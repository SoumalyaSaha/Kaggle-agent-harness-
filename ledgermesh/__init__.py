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

"""LedgerMesh v2 core: units, identity graph, constraint register.

Pure standard-library verification layer for engineering harnesses:
the same quantity must agree (after unit conversion) everywhere it
appears, and every hard constraint must pass before work is done.
"""

from .assurance import build_assurance_card, ledger_digest, verify_assurance_card
from .formulas import CellEntry, FormulaFinding, audit_formulas, parse_refs
from .identity import Finding, IdentityGraph, Mention
from .rating import rate_deliverable
from .register import Constraint, GateResult, Register
from .repair import rank_repairs, repair_plan_text
from .units import UnitError, canonical, close, convert, dimension_of, parse_unit
from .verifiers import VerificationCache, evaluate_register, verify_ledger
from .workir import WorkCheck, WorkIR, WorkLink, WorkQuantity

__all__ = [
    "CellEntry", "Constraint", "Finding", "FormulaFinding", "GateResult",
    "IdentityGraph", "Mention", "Register", "UnitError",
    "VerificationCache", "WorkCheck", "WorkIR", "WorkLink", "WorkQuantity",
    "audit_formulas", "build_assurance_card",
    "canonical", "close", "convert", "dimension_of", "evaluate_register",
    "ledger_digest", "parse_refs", "parse_unit", "rank_repairs",
    "rate_deliverable", "repair_plan_text", "verify_assurance_card",
    "verify_ledger",
]

__version__ = "0.1.0"
