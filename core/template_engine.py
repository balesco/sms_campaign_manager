"""
Template Engine – handles %variable% substitution.
"""
from __future__ import annotations

import re
from typing import Any

VARIABLE_PATTERN = re.compile(r"%(\w+)%", re.IGNORECASE)


def extract_variables(template: str) -> list[str]:
    """Return unique variable names found in the template (lowercased)."""
    return list({m.lower() for m in VARIABLE_PATTERN.findall(template)})


def render(template: str, context: dict[str, Any]) -> str:
    """Replace all %var% placeholders with values from context (case-insensitive)."""
    lower_ctx = {k.lower(): str(v) for k, v in context.items()}

    def replace(m: re.Match) -> str:
        key = m.group(1).lower()
        return lower_ctx.get(key, m.group(0))  # keep original if missing

    return VARIABLE_PATTERN.sub(replace, template)


def find_unknown_variables(template: str, available_columns: list[str]) -> list[str]:
    """Return variables in the template that have no matching column."""
    lower_cols = {c.lower() for c in available_columns}
    return [v for v in extract_variables(template) if v not in lower_cols]


def validate_template(template: str, available_columns: list[str]) -> tuple[bool, list[str]]:
    """Return (is_valid, list_of_unknown_vars)."""
    unknowns = find_unknown_variables(template, available_columns)
    return len(unknowns) == 0, unknowns
