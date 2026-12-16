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

"""Proof-carrying assurance card for one ledger verification.

An assurance card binds a ledger payload to its verification report:
the ledger's SHA-256 (over canonical JSON), the verdicts, counts and
evidence, and a card hash over all of that. :func:`verify_assurance_card`
recomputes the hash, so any later edit to the card is detectable.
This is integrity evidence, not a signature: the harness holds no keys
by design, so the card proves *what was checked* and binds it to the
*exact ledger bytes*, nothing more.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

CARD_FORMAT = "ledgermesh-assurance-card/1"


def canonical_json(obj: Any) -> str:
    """Returns deterministic JSON (sorted keys, compact separators)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ledger_digest(payload: dict) -> str:
    """Returns the SHA-256 of a ledger payload's canonical JSON.

    The volatile `emit_assurance_card` flag is excluded so requesting a
    card never changes the ledger identity.
    """
    body = {k: v for k, v in (payload or {}).items()
            if k != "emit_assurance_card"}
    return _sha256(canonical_json(body))


def build_assurance_card(payload: dict, report: dict,
                         model: str = "",
                         generated_at: str = "") -> dict:
    """Builds an assurance card binding `payload` to `report`.

    Args:
        payload: The ledger payload that was verified.
        report: The `verify_ledger` report dict for that payload.
        model: Declared model name for provenance (may be "").
        generated_at: Caller-supplied timestamp string (may be "");
            kept caller-supplied so cards are reproducible in tests.
    """
    register = report.get("register", {}) or {}
    summary = report.get("summary", {}) or {}
    card: dict[str, Any] = {
        "format": CARD_FORMAT,
        "ledger_sha256": ledger_digest(payload),
        "model": model,
        "generated_at": generated_at,
        "ok": bool(report.get("ok", False)),
        "gate_allows_finish": bool(report.get("gate_allows_finish", False)),
        "counts": {
            "mentions": len(payload.get("mentions", []) or []),
            "constraints": len(payload.get("constraints", []) or []),
            "cells": len(payload.get("cells", []) or []),
            "identity_findings": len(report.get("findings", []) or []),
            "formula_findings":
                len(report.get("formula_findings", []) or []),
            "blockers": len(report.get("blockers", []) or []),
        },
        "summary": summary,
        "constraints": [
            {
                "id": c.get("id", ""), "kind": c.get("kind", ""),
                "status": c.get("status", ""),
                "evidence": c.get("evidence", ""),
            }
            for c in register.get("constraints", []) or []
        ],
        "findings": [
            {"code": f.get("code", ""), "mentions": f.get("mentions", [])}
            for f in report.get("findings", []) or []
        ],
        "formula_findings": [
            {"code": f.get("code", ""), "coord": f.get("coord", "")}
            for f in report.get("formula_findings", []) or []
        ],
        "blockers": list(report.get("blockers", []) or []),
    }
    card["card_sha256"] = _sha256(canonical_json(card))
    return card


def verify_assurance_card(card: dict) -> bool:
    """Returns True if `card`'s hash matches its content (untampered)."""
    if not isinstance(card, dict) or "card_sha256" not in card:
        return False
    body = {k: v for k, v in card.items() if k != "card_sha256"}
    return _sha256(canonical_json(body)) == card["card_sha256"]
