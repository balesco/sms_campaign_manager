"""
Validators – phone numbers, contacts, and campaign data.
"""
from __future__ import annotations

import re

# Basic international format: optional +, digits, spaces, dashes, parentheses
PHONE_RE = re.compile(r"^\+?[\d\s\-().]{7,20}$")


def normalize_phone(phone: str) -> str:
    """Strip spaces and formatting, keep leading +."""
    return re.sub(r"[\s\-().]", "", str(phone).strip())


def is_valid_phone(phone: str) -> bool:
    p = normalize_phone(phone)
    return bool(PHONE_RE.match(p)) and len(re.sub(r"\D", "", p)) >= 7


def validate_contacts(contacts: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Returns (valid, invalid, duplicates).
    Normalizes phone numbers in-place for valid entries.
    """
    valid: list[dict] = []
    invalid: list[dict] = []
    seen: set[str] = set()
    duplicates: list[dict] = []

    for c in contacts:
        phone = normalize_phone(c.get("phone", ""))
        if not is_valid_phone(phone):
            invalid.append({**c, "_reason": "Numéro invalide"})
            continue
        c["phone"] = phone
        if phone in seen:
            duplicates.append(c)
        else:
            seen.add(phone)
            valid.append(c)

    return valid, invalid, duplicates
