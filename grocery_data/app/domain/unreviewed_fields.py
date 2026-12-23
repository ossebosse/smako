"""What is kept of a public offer field nobody has reviewed yet.

Such a field may be a purchase condition, so the offer that has it is held back
while the shop's other offers are used (owner decision 2026-12-22).
"""
import re

_CODE = re.compile(r"[A-Za-z0-9_-]{1,12}")


def shape(value):
    """The value to review the field by: codes, numbers and flags. Free text is never kept, only its length."""
    if value is None or isinstance(value, bool | int | float) or (
            isinstance(value, str) and _CODE.fullmatch(value)):
        return value
    if isinstance(value, list) and 0 < len(value) <= 5 and all(
            isinstance(v, str) and _CODE.fullmatch(v) for v in value):
        return list(value)
    return f"{type(value).__name__}[{len(value)}]" if isinstance(value, str | list | dict) else type(value).__name__


def unknown(part, allowed, where):
    """[{"field", "value"}] for the keys of ``part`` that are not in ``allowed``."""
    return [{"field": f"{where}.{k}", "value": shape(part[k])} for k in sorted(set(part) - set(allowed))]
