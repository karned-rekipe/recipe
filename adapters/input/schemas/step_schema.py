from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID as StdUUID

from arclith.adapters.input.schemas.base_schema import BaseSchema
from domain.models.preparation_constraint import PreparationConstraintKind, PreparationDurationType
from domain.models.recipe_line_origin import RecipeLineOrigin


class PreparationConstraintSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str = Field(..., min_length=1, max_length=120, pattern=r"^[a-z0-9][a-z0-9._:-]*$")
    label: str = Field(..., min_length=1, max_length=200)
    kind: PreparationConstraintKind
    duration_type: PreparationDurationType
    duration_minutes: int = Field(..., ge=1, le=60 * 24 * 30)
    depends_on: list[str] = Field(default_factory=list)
    reminder_lead_minutes: int | None = Field(default=None, ge=1, le=60 * 24 * 30)
    scales_with_servings: bool = False


class StepSchema(BaseSchema):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [{
                "uuid": "01951234-0001-7abc-def0-000000000001",
                "created_at": "2026-03-17T10:00:00+00:00",
                "updated_at": "2026-03-17T10:00:00+00:00",
                "created_by": None,
                "updated_by": None,
                "deleted_at": None,
                "deleted_by": None,
                "is_deleted": False,
                "version": 1,
                "name": "Préparer la pâte",
                "description": "Mélanger farine, eau, levure et sel jusqu'à obtenir une pâte lisse.",
                "cooking_time": None,
                "rest_time": 60,
                "preparation_time": 15,
                "timing_constraints": [],
                "main_image": None,
                "secondary_images": [],
                "rank": 1,
                "total_time": 75,
            }]
        },
    )

    name: str
    description: str | None = None
    cooking_time: int | None = Field(None, ge=0)
    rest_time: int | None = Field(None, ge=0)
    preparation_time: int | None = Field(None, ge=0)
    timing_constraints: list[PreparationConstraintSchema] = Field(default_factory=list)
    main_image: str | None = None
    secondary_images: list[str] = []
    rank: int = Field(..., ge=1)
    component_uuid: StdUUID | None = None
    source_recipe_uuid: StdUUID | None = None
    line_origin: RecipeLineOrigin = RecipeLineOrigin.manual
    total_time: int
