"""Which iOS and iPadOS versions Homescreen is known to work with.

Three levels:
- "tested":      a write was verified on a real device (or the simulator) on this version.
- "expected":    iOS 18 or later. The same USB services, layout format and App Library handling
                 apply, but nobody has confirmed a write on this exact version yet. Every apply
                 is still backed up first and read back after.
- "unsupported": before iOS 18. Reading usually works. Gaps don't exist there, so they are never
                 sent, and a write is at your own risk.

Apple's numbering went from 18 straight to 26, so there are no versions 19 to 25.
"""

from __future__ import annotations

from typing import Any

MIN_MAJOR = 18
GAPS_SINCE = 18  # icons can be placed anywhere on a page (fixedLocations) from iOS 18

# (major, minor) pairs with a verified write
TESTED = {
    "iPhone": {(26, 6), (27, 0), (27, 2)},
    "iPad": {(26, 6)},
}


def parse(version: str | None) -> tuple[int, int] | None:
    try:
        parts = [int(x) for x in str(version).split(".")[:2]]
    except (TypeError, ValueError):
        return None
    return (parts[0], parts[1] if len(parts) > 1 else 0) if parts else None


def family(product_type: str | None) -> str:
    """'iPad' or 'iPhone' (which also covers iPod touch and any iPhone with its own grid)."""
    return "iPad" if str(product_type or "").startswith("iPad") else "iPhone"


def os_name(product_type: str | None) -> str:
    return "iPadOS" if family(product_type) == "iPad" else "iOS"


def supports_gaps(version: str | None) -> bool:
    v = parse(version)
    return v is None or v[0] >= GAPS_SINCE  # unknown (fixture, simulator): assume current


def support(version: str | None, product_type: str | None = None) -> dict[str, Any]:
    v = parse(version)
    name = os_name(product_type)
    if v is None:
        return {"level": "unknown", "note": ""}
    if v[0] < MIN_MAJOR:
        return {"level": "unsupported",
                "note": f"{name} {version} is older than {name} {MIN_MAJOR}, the oldest version Homescreen "
                        "is written for. Reading should work; applying is at your own risk, and gaps are not sent."}
    if v in TESTED[family(product_type)]:
        return {"level": "tested", "note": ""}
    return {"level": "expected",
            "note": f"Homescreen is written for {name} {MIN_MAJOR} and later, but a write hasn't been confirmed "
                    f"on {name} {version} yet. Your layout is backed up before the write and checked after it."}
