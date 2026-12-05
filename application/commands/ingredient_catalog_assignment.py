from pydantic import BaseModel, ConfigDict, Field, model_validator
from uuid import UUID


class IngredientCatalogAssignmentPatchCommand(BaseModel):
    """Requested partial change to Recipe-owned ingredient assignments."""

    model_config = ConfigDict(extra="forbid")

    rayon_uuid: UUID | None = None
    main_supplier_uuid: UUID | None = None
    secondary_supplier_uuids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_one_assignment(self) -> "IngredientCatalogAssignmentPatchCommand":
        if not self.model_fields_set:
            raise ValueError("At least one catalog assignment field must be provided")
        return self

    def updates(self) -> dict[str, UUID | list[UUID] | None]:
        return self.model_dump(exclude_unset=True)
