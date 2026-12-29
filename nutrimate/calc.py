"""Deterministic nutrition arithmetic. No LLM ever supplies these numbers."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

GRAM_UNITS = {"g", "gm", "gram", "grams"}


def D(x) -> Decimal:
    return Decimal(str(x))


def r2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Nutrients:
    kcal: Decimal
    protein_g: Decimal
    carb_g: Decimal
    fat_g: Decimal

    def __add__(self, other: "Nutrients") -> "Nutrients":
        return Nutrients(
            self.kcal + other.kcal,
            self.protein_g + other.protein_g,
            self.carb_g + other.carb_g,
            self.fat_g + other.fat_g,
        )

    def rounded(self) -> "Nutrients":
        return Nutrients(r2(self.kcal), r2(self.protein_g), r2(self.carb_g), r2(self.fat_g))

    def as_floats(self) -> dict[str, float]:
        return {
            "kcal": float(self.kcal),
            "protein_g": float(self.protein_g),
            "carb_g": float(self.carb_g),
            "fat_g": float(self.fat_g),
        }


ZERO = Nutrients(D(0), D(0), D(0), D(0))


def scale(per_100g: Nutrients, grams) -> Nutrients:
    """Nutrients for `grams` of a food given its per-100 g values."""
    factor = D(grams) / D(100)
    return Nutrients(
        per_100g.kcal * factor,
        per_100g.protein_g * factor,
        per_100g.carb_g * factor,
        per_100g.fat_g * factor,
    )


def atwater_warning(n: Nutrients, tolerance: float = 0.15, min_kcal: float = 20) -> str | None:
    """Flag data where kcal disagrees with 4P + 4C + 9F by more than `tolerance`."""
    if n.kcal < D(min_kcal):
        return None
    expected = 4 * n.protein_g + 4 * n.carb_g + 9 * n.fat_g
    if abs(expected - n.kcal) > n.kcal * D(str(tolerance)):
        return (
            f"calories ({float(n.kcal):.0f}) do not match macros "
            f"(4P+4C+9F = {float(expected):.0f}); check the food data"
        )
    return None


def implausible_reason(n: Nutrients) -> str | None:
    """Numbers that cannot be right for a food: more kcal than pure fat, or kcal more than 25% away
    from 4P + 4C + 9F. Same rule as db/005_food_quality.sql."""
    if n.kcal > D(900):
        return f"{float(n.kcal):.0f} kcal/100 g is more than pure fat"
    expected = 4 * n.protein_g + 4 * n.carb_g + 9 * n.fat_g
    if n.kcal >= D(20) and abs(expected - n.kcal) > n.kcal * D("0.25"):
        return f"{float(n.kcal):.0f} kcal/100 g but the macros give {float(expected):.0f}"
    return None


def indb_quality(kcal: float, protein: float, carb: float, fat: float) -> str:
    """Quality label for raw INDB numbers: 'implausible' or 'unverified'."""
    bad = implausible_reason(Nutrients(D(kcal), D(protein), D(carb), D(fat)))
    return "implausible" if bad else "unverified"
