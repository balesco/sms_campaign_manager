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


def apply_default_country_code(phone: str, default_code: str) -> str:
    """
    Prepend `default_code` (e.g. '+235') to a number that doesn't already
    carry a country code. Numbers already starting with '+' are left as-is
    (assumed already international) so this never overrides an explicit
    country code the user imported on purpose.
    """
    phone = phone.strip()
    if not default_code or not phone:
        return phone

    default_code = default_code if default_code.startswith("+") else f"+{default_code}"
    digits_code = default_code.lstrip("+")

    if phone.startswith("+"):
        return phone
    if phone.startswith("00"):
        return "+" + phone[2:]
    if phone.startswith(digits_code):
        return "+" + phone
    # Local format (e.g. a leading trunk '0') — strip it, then prepend the code.
    local = phone[1:] if phone.startswith("0") else phone
    return default_code + local


def validate_contacts(contacts: list[dict],
                       default_country_code: str = "") -> tuple[list[dict], list[dict], list[dict]]:
    """
    Returns (valid, invalid, duplicates).
    Normalizes phone numbers in-place for valid entries, applying
    `default_country_code` to numbers that don't already have one.
    """
    valid: list[dict] = []
    invalid: list[dict] = []
    seen: set[str] = set()
    duplicates: list[dict] = []

    for c in contacts:
        phone = normalize_phone(c.get("phone", ""))
        if default_country_code:
            phone = apply_default_country_code(phone, default_country_code)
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
