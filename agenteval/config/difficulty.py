"""
Difficulty Level Configuration

Centralized difficulty-level configuration. All difficulty definitions,
colors, and sort orders are read from this module.
To extend the available levels, update the DIFFICULTY_LEVELS list only.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class DifficultyLevel:
    """Difficulty level definition."""

    id: str  # "L1", "L2", "L3"
    name: str  # Display name, e.g. "L1 - Basic"
    description: str  # Detailed definition used in report tooltips
    color: str  # Chart color in rgba
    color_light: str  # Lighter chart color for secondary datasets
    badge_bg: str  # Badge background color
    badge_text: str  # Badge text color
    order: int  # Sort priority


# =============================================================================
# Default difficulty configuration. Add new entries here when extending levels.
# =============================================================================

DIFFICULTY_LEVELS: List[DifficultyLevel] = [
    DifficultyLevel(
        id="L1",
        name="L1 - Basic",
        description="Single-step task | Complete parameters | Read-only query with no side effects",
        color="rgba(72, 187, 120, 0.8)",
        color_light="rgba(72, 187, 120, 0.4)",
        badge_bg="#c6f6d5",
        badge_text="#22543d",
        order=1,
    ),
    DifficultyLevel(
        id="L2",
        name="L2 - Intermediate",
        description="2-3 steps with ordering dependencies | Requires 1-2 follow-up questions | Involves reversible asset changes",
        color="rgba(237, 137, 54, 0.8)",
        color_light="rgba(237, 137, 54, 0.4)",
        badge_bg="#fefcbf",
        badge_text="#744210",
        order=2,
    ),
    DifficultyLevel(
        id="L3",
        name="L3 - Advanced",
        description="4+ steps or conditional branches | Highly ambiguous information or layered intent | Irreversible, large-value, or cross-chain actions",
        color="rgba(245, 101, 101, 0.8)",
        color_light="rgba(245, 101, 101, 0.4)",
        badge_bg="#fed7d7",
        badge_text="#742a2a",
        order=3,
    ),
]

# =============================================================================
# Convenience accessors
# =============================================================================


def get_valid_difficulty_ids() -> set:
    """Return the set of valid difficulty IDs for case validation."""
    return {d.id for d in DIFFICULTY_LEVELS}


def get_difficulty_order() -> List[str]:
    """Return ordered difficulty IDs, including `unspecified`, for reports."""
    return [d.id for d in sorted(DIFFICULTY_LEVELS, key=lambda x: x.order)] + [
        "unspecified"
    ]


def get_difficulty_by_id(difficulty_id: str) -> Optional[DifficultyLevel]:
    """Return the difficulty configuration for a given ID."""
    for d in DIFFICULTY_LEVELS:
        if d.id == difficulty_id:
            return d
    return None


def get_difficulty_color_map() -> Dict[str, str]:
    """Return the difficulty-to-color mapping used by charts."""
    result = {d.id: d.color for d in DIFFICULTY_LEVELS}
    result["unspecified"] = "rgba(160, 174, 192, 0.8)"
    return result


def get_difficulty_color_light_map() -> Dict[str, str]:
    """Return the light-color mapping used by secondary chart datasets."""
    result = {d.id: d.color_light for d in DIFFICULTY_LEVELS}
    result["unspecified"] = "rgba(160, 174, 192, 0.4)"
    return result


def get_difficulty_css() -> str:
    """Generate CSS rules related to difficulty badges."""
    lines = []
    for d in DIFFICULTY_LEVELS:
        lines.append(
            f"        .diff-{d.id} {{ background: {d.badge_bg}; color: {d.badge_text}; }}"
        )
    lines.append(
        "        .diff-unspecified { background: #e2e8f0; color: #4a5568; }"
    )
    return "\n".join(lines)


def get_difficulty_definitions() -> List[Dict[str, str]]:
    """Return difficulty definitions for report tooltips."""
    return [
        {"id": d.id, "name": d.name, "description": d.description}
        for d in sorted(DIFFICULTY_LEVELS, key=lambda x: x.order)
    ]
