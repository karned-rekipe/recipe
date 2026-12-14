from enum import Enum

from pydantic import BaseModel, Field, field_validator


class PreparationConstraintKind(str, Enum):
    ACTIVE = "active"
    COOKING = "cooking"
    RESTING = "resting"
    MARINATING = "marinating"
    SOAKING = "soaking"
    THAWING = "thawing"
    WAITING = "waiting"


class PreparationDurationType(str, Enum):
    ACTIVE = "active"
    PASSIVE = "passive"


class PreparationConstraint(BaseModel):
    """A deterministic timing constraint attached to one recipe step.

    ``depends_on`` contains constraint keys that must finish before this
    constraint can start. Keys are stable within the recipe so a meal-plan
    snapshot can reconcile generated tasks across recipe refreshes.
    """

    key: str = Field(..., min_length=1, max_length=120, pattern=r"^[a-z0-9][a-z0-9._:-]*$")
    label: str = Field(..., min_length=1, max_length=200)
    kind: PreparationConstraintKind
    duration_type: PreparationDurationType
    duration_minutes: int = Field(..., ge=1, le=60 * 24 * 30)
    depends_on: list[str] = Field(default_factory=list)
    reminder_lead_minutes: int | None = Field(default=None, ge=1, le=60 * 24 * 30)
    scales_with_servings: bool = False

    @field_validator("key", "label", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("depends_on")
    @classmethod
    def dependencies_are_unique(cls, value: list[str]) -> list[str]:
        normalized = [dependency.strip() for dependency in value]
        if any(not dependency for dependency in normalized):
            raise ValueError("constraint dependencies cannot be empty")
        if len(normalized) != len(set(normalized)):
            raise ValueError("constraint dependencies must be unique")
        return normalized
