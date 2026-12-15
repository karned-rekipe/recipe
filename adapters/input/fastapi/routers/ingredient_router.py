from typing import Annotated
from uuid import UUID as StdUUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from uuid6 import UUID

from adapters.input.fastapi.dependencies import inject_tenant_uri, require_auth
from adapters.input.schemas.duplicate_schema import (
    DuplicateGroupSchema,
    DuplicateMergeResultSchema,
    DuplicateMergeSchema,
)
from adapters.input.schemas.ingredient_schema import (
    IngredientAIEnrichmentRequestSchema,
    IngredientAIEnrichmentResponseSchema,
    IngredientCreatedSchema,
    IngredientCreateSchema,
    IngredientImageGenerationResponseSchema,
    IngredientImageGenerationRequestSchema,
    IngredientPatchSchema,
    IngredientSchema,
    IngredientUnitConversionRequestSchema,
    IngredientUnitConversionResponseSchema,
    IngredientUpdateSchema,
)
from adapters.input.schemas.ingredient_enrichment_suggestion_schema import (
    IngredientEnrichmentSuggestionActionSchema,
    IngredientEnrichmentSuggestionCreatedSchema,
    IngredientEnrichmentSuggestionCreateSchema,
    IngredientEnrichmentSuggestionSchema,
)
from adapters.input.schemas.recipe_schema import RecipeSchema
from application.services.ingredient_enrichment_suggestion_service import (
    IngredientEnrichmentSuggestionError,
    IngredientEnrichmentSuggestionService,
)
from application.services.ingredient_service import (
    IngredientAIEnrichmentUnavailableError,
    IngredientDuplicateMergeError,
    IngredientImageGenerationUnavailableError,
    IngredientReferenceError,
    IngredientService,
    IngredientUnitConversionError,
)
from application.services.recipe_service import RecipeMergeConflict, RecipeService
from arclith.adapters.input.fastapi.dependencies import get_duration_ms
from arclith.adapters.input.schemas.response_wrapper import (
    ApiResponse,
    PaginatedResponse,
    ResponseMetadata,
    paginated_response,
    success_response,
)
from arclith.domain.ports.logger import Logger
from domain.models.ingredient import Ingredient, MediaProfile
from domain.models.ingredient_enrichment_suggestion import (
    IngredientEnrichmentSuggestion,
)


class IngredientRouter:
    def __init__(
        self,
        service: IngredientService,
        logger: Logger,
        recipe_service: RecipeService | None = None,
        suggestion_service: IngredientEnrichmentSuggestionService | None = None,
    ) -> None:
        self._service = service
        self._logger = logger
        self._recipe_service = recipe_service
        self._suggestion_service = suggestion_service
        self.router = APIRouter(
            prefix="/v1/ingredients",
            tags=["ingredients"],
            dependencies=[Depends(inject_tenant_uri)],
        )
        self._register_routes()

    def _register_routes(self) -> None:
        self.router.add_api_route(
            methods=["POST"],
            path="/",
            endpoint=self.create_ingredient,
            summary="Create ingredient",
            response_model=ApiResponse[IngredientCreatedSchema],
            status_code=201,
            responses={
                400: {"description": "Invalid payload"},
                422: {"description": "Validation failed"},
            },
        )
        self.router.add_api_route(
            methods=["GET"],
            path="/",
            endpoint=self.list_ingredients,
            summary="List ingredients",
            response_model=PaginatedResponse[IngredientSchema],
            status_code=200,
        )
        self.router.add_api_route(
            methods=["GET"],
            path="/duplicates",
            endpoint=self.list_duplicates,
            summary="List ingredient duplicate groups",
            response_model=ApiResponse[list[DuplicateGroupSchema]],
            status_code=200,
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/duplicates/merge",
            endpoint=self.merge_duplicates,
            summary="Merge ingredient duplicates",
            response_model=ApiResponse[DuplicateMergeResultSchema],
            status_code=200,
            responses={409: {"description": "Merge conflict"}},
            dependencies=[Depends(require_auth)],
        )
        self.router.add_api_route(
            methods=["GET"],
            path="/{uuid}",
            endpoint=self.get_ingredient,
            summary="Get ingredient",
            response_model=ApiResponse[IngredientSchema],
            status_code=200,
            responses={
                404: {"description": "Ingredient not found"},
            },
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/main-image",
            endpoint=self.generate_ingredient_image,
            summary="Generate an ingredient image suggestion",
            response_model=ApiResponse[IngredientImageGenerationResponseSchema],
            status_code=201,
            responses={
                404: {"description": "Ingredient not found"},
                502: {"description": "Ingredient image generation failed"},
                503: {"description": "Ingredient image generation unavailable"},
            },
            dependencies=[Depends(require_auth)],
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/ai-enrich",
            endpoint=self.complete_ingredient_with_ai,
            summary="Complete an ingredient through the internal AI agent",
            response_model=ApiResponse[IngredientAIEnrichmentResponseSchema],
            status_code=200,
            responses={
                404: {"description": "Ingredient not found"},
                502: {"description": "Ingredient completion failed"},
                503: {"description": "Ingredient completion unavailable"},
            },
            dependencies=[Depends(require_auth)],
        )
        self.router.add_api_route(
            methods=["PUT"],
            path="/{uuid}",
            endpoint=self.update_ingredient,
            summary="Replace ingredient",
            status_code=204,
            responses={
                404: {"description": "Ingredient not found"},
                412: {
                    "description": "Precondition Failed (version mismatch via If-Match)"
                },
                422: {"description": "Validation failed"},
            },
        )
        self.router.add_api_route(
            methods=["PATCH"],
            path="/{uuid}",
            endpoint=self.patch_ingredient,
            summary="Partially update ingredient",
            status_code=204,
            responses={
                404: {"description": "Ingredient not found"},
                412: {
                    "description": "Precondition Failed (version mismatch via If-Match)"
                },
                422: {"description": "Validation failed"},
            },
        )
        self.router.add_api_route(
            methods=["DELETE"],
            path="/{uuid}",
            endpoint=self.delete_ingredient,
            summary="Delete ingredient",
            status_code=204,
            responses={
                404: {"description": "Ingredient not found"},
                409: {"description": "Ingredient is used by at least one recipe"},
            },
            dependencies=[Depends(require_auth)],
        )
        self.router.add_api_route(
            methods=["GET"],
            path="/{uuid}/recipes",
            endpoint=self.list_recipes_for_ingredient,
            summary="List recipes using ingredient",
            response_model=PaginatedResponse[RecipeSchema],
            status_code=200,
            responses={
                404: {"description": "Ingredient not found"},
            },
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/duplicate",
            endpoint=self.duplicate_ingredient,
            summary="Duplicate ingredient",
            response_model=ApiResponse[IngredientCreatedSchema],
            status_code=201,
            responses={
                404: {"description": "Ingredient not found"},
            },
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/convert",
            endpoint=self.convert_unit,
            summary="Convert an ingredient quantity between units",
            response_model=ApiResponse[IngredientUnitConversionResponseSchema],
            status_code=200,
            responses={422: {"description": "Conversion unavailable"}},
        )
        self.router.add_api_route(
            methods=["GET"],
            path="/{uuid}/enrichment-suggestions",
            endpoint=self.list_enrichment_suggestions,
            summary="List ingredient enrichment suggestions",
            response_model=ApiResponse[list[IngredientEnrichmentSuggestionSchema]],
            status_code=200,
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/enrichment-suggestions",
            endpoint=self.create_enrichment_suggestion,
            summary="Create ingredient enrichment suggestion",
            response_model=ApiResponse[IngredientEnrichmentSuggestionCreatedSchema],
            status_code=201,
            responses={404: {"description": "Ingredient not found"}},
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/enrichment-suggestions/{suggestion_uuid}/apply",
            endpoint=self.apply_enrichment_suggestion,
            summary="Apply ingredient enrichment suggestion",
            response_model=ApiResponse[IngredientEnrichmentSuggestionSchema],
            status_code=200,
        )
        self.router.add_api_route(
            methods=["POST"],
            path="/{uuid}/enrichment-suggestions/{suggestion_uuid}/reject",
            endpoint=self.reject_enrichment_suggestion,
            summary="Reject ingredient enrichment suggestion",
            response_model=ApiResponse[IngredientEnrichmentSuggestionSchema],
            status_code=200,
        )

    @staticmethod
    def _to_uuid6(uuid: StdUUID) -> UUID:
        return UUID(str(uuid))

    async def generate_ingredient_image(
        self,
        uuid: StdUUID,
        payload: IngredientImageGenerationRequestSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientImageGenerationResponseSchema]:
        """Generate a constrained image suggestion through the internal agent."""
        del payload
        try:
            result = await self._service.generate_main_image_suggestion(
                self._to_uuid6(uuid)
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Ingredient not found") from exc
        except IngredientImageGenerationUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        self._logger.info(
            "✅ Ingredient image suggestion generated via HTTP",
            uuid=str(uuid),
            run_uuid=result.run_uuid,
            suggestion_uuid=result.suggestion_uuid,
        )
        return success_response(
            IngredientImageGenerationResponseSchema.model_validate(
                result.model_dump(mode="python")
            ),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def complete_ingredient_with_ai(
        self,
        uuid: StdUUID,
        payload: IngredientAIEnrichmentRequestSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientAIEnrichmentResponseSchema]:
        """Complete one ingredient through the Recipe-owned facade."""
        del payload
        try:
            result = await self._service.complete_with_ai(self._to_uuid6(uuid))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Ingredient not found") from exc
        except IngredientAIEnrichmentUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        self._logger.info(
            "Ingredient completed through internal AI agent via HTTP",
            uuid=str(uuid),
            run_uuid=result.run_uuid,
            suggestion_uuid=result.suggestion_uuid,
            image_generated=result.image_generated,
        )
        return success_response(
            IngredientAIEnrichmentResponseSchema.model_validate(
                result.model_dump(mode="python")
            ),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def create_ingredient(
        self,
        payload: IngredientCreateSchema,
        response: Response,
        request: Request,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
        prefer: Annotated[str | None, Header()] = None,
    ) -> ApiResponse[IngredientCreatedSchema] | ApiResponse[IngredientSchema]:
        """Create a new ingredient."""
        try:
            result = await self._service.create(
                Ingredient(
                    name=payload.name,
                    rayon_uuid=self._to_uuid6(payload.rayon_uuid)
                    if payload.rayon_uuid is not None
                    else None,
                    group_uuid=self._to_uuid6(payload.group_uuid)
                    if payload.group_uuid is not None
                    else None,
                    main_supplier_uuid=self._to_uuid6(payload.main_supplier_uuid)
                    if payload.main_supplier_uuid is not None
                    else None,
                    secondary_supplier_uuids=[
                        self._to_uuid6(uuid)
                        for uuid in payload.secondary_supplier_uuids
                    ],
                    green_score=payload.green_score,
                    unit=payload.unit,
                    quantity=payload.quantity,
                    season_months=payload.season_months,
                    media_profile=payload.media_profile,
                    seasonality_profile=payload.seasonality_profile,
                    nutrition_profile=payload.nutrition_profile,
                    sustainability_profile=payload.sustainability_profile,
                    allergen_profile=payload.allergen_profile,
                    unit_profile=payload.unit_profile,
                    package_profiles=payload.package_profiles,
                    substitution_profile=payload.substitution_profile,
                    enrichment_profile=payload.enrichment_profile,
                )
            )
        except IngredientReferenceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        location = f"{request.url.path.rstrip('/')}/{result.uuid}"
        response.headers["Location"] = location
        response.headers["Link"] = (
            f'<{location}>; rel="self", <{location}/duplicate>; rel="duplicate"'
        )

        if prefer and "return=representation" in prefer.lower():
            return success_response(
                IngredientSchema.model_validate(
                    await self._service.hydrate_ingredient(result)
                ),
                metadata=ResponseMetadata(duration_ms=int(duration_ms)),
            )

        return success_response(
            IngredientCreatedSchema(uuid=result.uuid),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def get_ingredient(
        self,
        uuid: StdUUID,
        response: Response,
        request: Request,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientSchema]:
        """Get an ingredient by its UUID."""
        result = await self._service.read(self._to_uuid6(uuid))
        if result is None:
            self._logger.warning("⚠️ Ingredient not found via HTTP", uuid=str(uuid))
            raise HTTPException(status_code=404, detail="Ingredient not found")

        response.headers["ETag"] = f'"{result.version}"'
        base = f"{request.url.path.rstrip('/')}"
        response.headers["Link"] = (
            f'<{base}>; rel="self", <{base}/duplicate>; rel="duplicate", </v1/ingredients>; rel="collection"'
        )

        suggested_media_profiles = await self._find_suggested_media_profiles([result])
        return success_response(
            IngredientSchema.model_validate(
                await self._service.hydrate_ingredient(
                    result,
                    suggested_media_profiles.get(str(result.uuid)),
                )
            ),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def update_ingredient(
        self,
        uuid: StdUUID,
        payload: IngredientUpdateSchema,
        response: Response,
        request: Request,
        if_match: Annotated[str | None, Header()] = None,
    ) -> None:
        """Replace an existing ingredient (PUT semantics)."""
        existing = await self._service.read(self._to_uuid6(uuid))
        if existing is None:
            self._logger.warning(
                "⚠️ Ingredient not found via HTTP (PUT)", uuid=str(uuid)
            )
            raise HTTPException(status_code=404, detail="Ingredient not found")

        if if_match:
            expected_version = int(if_match.strip('"').lstrip("vV"))
            if existing.version != expected_version:
                self._logger.warning(
                    "⚠️ Version mismatch (optimistic lock failure)",
                    uuid=str(uuid),
                    expected=expected_version,
                    current=existing.version,
                )
                raise HTTPException(
                    status_code=412,
                    detail=f"Version mismatch: expected v{expected_version}, current v{existing.version}",
                )

        try:
            updated = await self._service.update(
                Ingredient(
                    uuid=self._to_uuid6(uuid),
                    name=payload.name,
                    rayon_uuid=self._to_uuid6(payload.rayon_uuid)
                    if payload.rayon_uuid is not None
                    else None,
                    group_uuid=self._to_uuid6(payload.group_uuid)
                    if payload.group_uuid is not None
                    else None,
                    main_supplier_uuid=self._to_uuid6(payload.main_supplier_uuid)
                    if payload.main_supplier_uuid is not None
                    else None,
                    secondary_supplier_uuids=[
                        self._to_uuid6(uuid)
                        for uuid in payload.secondary_supplier_uuids
                    ],
                    green_score=payload.green_score,
                    unit=payload.unit,
                    quantity=payload.quantity,
                    season_months=payload.season_months,
                    media_profile=payload.media_profile,
                    seasonality_profile=payload.seasonality_profile,
                    nutrition_profile=payload.nutrition_profile,
                    sustainability_profile=payload.sustainability_profile,
                    allergen_profile=payload.allergen_profile,
                    unit_profile=payload.unit_profile,
                    package_profiles=payload.package_profiles,
                    substitution_profile=payload.substitution_profile,
                    enrichment_profile=payload.enrichment_profile,
                )
            )
        except IngredientReferenceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        response.headers["Content-Location"] = f"/v1/ingredients/{uuid}"
        response.headers["ETag"] = f'"{updated.version}"'

    async def patch_ingredient(
        self,
        uuid: StdUUID,
        payload: IngredientPatchSchema,
        response: Response,
        request: Request,
        if_match: Annotated[str | None, Header()] = None,
    ) -> None:
        """Partially update an ingredient (PATCH semantics)."""
        existing = await self._read_ingredient_or_raise(uuid, operation="PATCH")
        self._assert_expected_version(uuid, existing, if_match)
        try:
            updated = await self._service.update(
                self._ingredient_from_patch(existing, payload)
            )
        except IngredientReferenceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        response.headers["Content-Location"] = f"/v1/ingredients/{uuid}"
        response.headers["ETag"] = f'"{updated.version}"'

    async def _read_ingredient_or_raise(
        self, uuid: StdUUID, *, operation: str
    ) -> Ingredient:
        ingredient = await self._service.read(self._to_uuid6(uuid))
        if ingredient is not None:
            return ingredient
        self._logger.warning(
            f"⚠️ Ingredient not found via HTTP ({operation})", uuid=str(uuid)
        )
        raise HTTPException(status_code=404, detail="Ingredient not found")

    def _assert_expected_version(
        self, uuid: StdUUID, ingredient: Ingredient, if_match: str | None
    ) -> None:
        if if_match is None:
            return
        expected_version = int(if_match.strip('"').lstrip("vV"))
        if ingredient.version == expected_version:
            return
        self._logger.warning(
            "⚠️ Version mismatch (optimistic lock failure)",
            uuid=str(uuid),
            expected=expected_version,
            current=ingredient.version,
        )
        raise HTTPException(
            status_code=412,
            detail=f"Version mismatch: expected v{expected_version}, current v{ingredient.version}",
        )

    def _ingredient_from_patch(
        self, existing: Ingredient, payload: IngredientPatchSchema
    ) -> Ingredient:
        updates = payload.model_dump(exclude_unset=True)
        self._discard_none_patch_values(updates)
        self._coerce_patch_uuids(updates)
        data = existing.model_dump(mode="python", exclude_computed_fields=True)
        data.update(updates)
        return Ingredient.model_validate(data)

    @staticmethod
    def _discard_none_patch_values(updates: dict) -> None:
        preserve_existing_if_none = {
            "name",
            "season_months",
            "media_profile",
            "seasonality_profile",
            "nutrition_profile",
            "sustainability_profile",
            "allergen_profile",
            "unit_profile",
            "package_profiles",
            "substitution_profile",
            "enrichment_profile",
        }
        for field_name in preserve_existing_if_none:
            if updates.get(field_name) is None:
                updates.pop(field_name, None)

    def _coerce_patch_uuids(self, updates: dict) -> None:
        for field_name in ("rayon_uuid", "group_uuid", "main_supplier_uuid"):
            if field_name in updates and updates[field_name] is not None:
                updates[field_name] = self._to_uuid6(updates[field_name])
        if "secondary_supplier_uuids" in updates:
            values = updates["secondary_supplier_uuids"] or []
            updates["secondary_supplier_uuids"] = [
                self._to_uuid6(value) for value in values
            ]

    async def delete_ingredient(self, uuid: StdUUID) -> None:
        """Soft-delete an ingredient."""
        if (
            self._recipe_service is not None
            and await self._recipe_service.is_ingredient_used(self._to_uuid6(uuid))
        ):
            raise HTTPException(
                status_code=409, detail="Ingredient is used by at least one recipe"
            )
        await self._service.delete(self._to_uuid6(uuid))

    async def list_recipes_for_ingredient(
        self,
        uuid: StdUUID,
        response: Response,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
        page: int = Query(1, ge=1, description="Page number (1-indexed)"),
        per_page: int = Query(20, ge=1, le=100, description="Items per page"),
    ) -> PaginatedResponse[RecipeSchema]:
        """List recipes referencing an ingredient."""
        ingredient = await self._service.read(self._to_uuid6(uuid))
        if ingredient is None:
            raise HTTPException(status_code=404, detail="Ingredient not found")
        if self._recipe_service is None:
            raise HTTPException(
                status_code=503, detail="Recipe service is not available"
            )

        offset = (page - 1) * per_page
        items, total = await self._recipe_service.find_page_filtered_hydrated(
            ingredient_uuid=self._to_uuid6(uuid),
            offset=offset,
            limit=per_page,
        )
        response.headers["X-Total-Count"] = str(total)
        return paginated_response(
            data=[RecipeSchema.model_validate(item) for item in items],
            total=total,
            page=page,
            per_page=per_page,
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def list_ingredients(
        self,
        response: Response,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
        page: int = Query(1, ge=1, description="Page number (1-indexed)"),
        per_page: int = Query(20, ge=1, le=100, description="Items per page"),
        name: str | None = Query(
            None, min_length=1, description="Filter by name (partial, case-insensitive)"
        ),
        group_uuid: StdUUID | None = Query(
            None, description="Filter by ingredient group UUID"
        ),
        rayon_uuid: StdUUID | None = Query(
            None, description="Filter by ingredient rayon UUID"
        ),
    ) -> PaginatedResponse[IngredientSchema]:
        """List all active (non-deleted) ingredients."""
        offset = (page - 1) * per_page
        items, total = await self._service.find_page_filtered(
            name=name,
            group_uuid=self._to_uuid6(group_uuid) if group_uuid is not None else None,
            rayon_uuid=self._to_uuid6(rayon_uuid) if rayon_uuid is not None else None,
            offset=offset,
            limit=per_page,
        )

        response.headers["X-Total-Count"] = str(total)

        suggested_media_profiles = await self._find_suggested_media_profiles(items)
        return paginated_response(
            data=[
                IngredientSchema.model_validate(item)
                for item in await self._service.hydrate_ingredients(
                    items, suggested_media_profiles
                )
            ],
            total=total,
            page=page,
            per_page=per_page,
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def list_duplicates(
        self,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[list[DuplicateGroupSchema]]:
        """List duplicate ingredient groups detected by normalized name."""
        return success_response(
            [
                DuplicateGroupSchema.model_validate(group)
                for group in await self._service.find_duplicate_groups()
            ],
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def merge_duplicates(
        self,
        payload: DuplicateMergeSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[DuplicateMergeResultSchema]:
        """Merge duplicate ingredients into an explicit canonical target."""
        if self._recipe_service is None:
            raise HTTPException(
                status_code=503, detail="Recipe service is not available"
            )
        try:
            result = await self._service.merge_duplicates(
                self._to_uuid6(payload.target_uuid),
                [self._to_uuid6(uuid) for uuid in payload.duplicate_uuids],
                self._recipe_service,
            )
        except (IngredientDuplicateMergeError, RecipeMergeConflict) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        return success_response(
            DuplicateMergeResultSchema.model_validate(result),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def duplicate_ingredient(
        self,
        uuid: StdUUID,
        response: Response,
        request: Request,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
        prefer: Annotated[str | None, Header()] = None,
    ) -> ApiResponse[IngredientCreatedSchema] | ApiResponse[IngredientSchema]:
        """Duplicate an ingredient, assigning it a new UUID."""
        result = await self._service.duplicate(self._to_uuid6(uuid))

        location = f"/v1/ingredients/{result.uuid}"
        response.headers["Location"] = location
        response.headers["Link"] = (
            f'<{location}>; rel="self", </v1/ingredients>; rel="collection"'
        )

        if prefer and "return=representation" in prefer.lower():
            return success_response(
                IngredientSchema.model_validate(
                    await self._service.hydrate_ingredient(result)
                ),
                metadata=ResponseMetadata(duration_ms=int(duration_ms)),
            )

        return success_response(
            IngredientCreatedSchema(uuid=result.uuid),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def convert_unit(
        self,
        uuid: StdUUID,
        payload: IngredientUnitConversionRequestSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientUnitConversionResponseSchema]:
        """Convert an ingredient quantity between global or ingredient-specific units."""
        try:
            result = await self._service.convert_unit(
                self._to_uuid6(uuid),
                payload.quantity,
                payload.from_unit,
                payload.to_unit,
            )
        except IngredientUnitConversionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return success_response(
            IngredientUnitConversionResponseSchema.model_validate(result),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def list_enrichment_suggestions(
        self,
        uuid: StdUUID,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[list[IngredientEnrichmentSuggestionSchema]]:
        """List enrichment suggestions for an ingredient."""
        suggestion_service = self._require_suggestion_service()
        suggestions = await suggestion_service.find_by_ingredient_uuid(
            self._to_uuid6(uuid)
        )
        return success_response(
            [
                IngredientEnrichmentSuggestionSchema.model_validate(item)
                for item in suggestions
            ],
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def _find_suggested_media_profiles(
        self,
        ingredients: list[Ingredient],
    ) -> dict[str, MediaProfile]:
        ingredients_without_image = [
            ingredient
            for ingredient in ingredients
            if not ingredient.media_profile.main_image_uri
            or not ingredient.media_profile.main_image_uri.strip()
        ]
        if self._suggestion_service is None or not ingredients_without_image:
            return {}
        return await self._suggestion_service.find_suggested_media_profiles(
            [ingredient.uuid for ingredient in ingredients_without_image]
        )

    async def create_enrichment_suggestion(
        self,
        uuid: StdUUID,
        payload: IngredientEnrichmentSuggestionCreateSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientEnrichmentSuggestionCreatedSchema]:
        """Create a traceable enrichment suggestion for an ingredient."""
        suggestion_service = self._require_suggestion_service()
        try:
            suggestion = await suggestion_service.create(
                IngredientEnrichmentSuggestion(
                    ingredient_uuid=self._to_uuid6(uuid),
                    run_uuid=self._to_uuid6(payload.run_uuid),
                    proposed_patch=payload.proposed_patch,
                    field_confidences=payload.field_confidences,
                    field_sources=payload.field_sources,
                    reasoning_summary=payload.reasoning_summary,
                )
            )
        except IngredientEnrichmentSuggestionError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return success_response(
            IngredientEnrichmentSuggestionCreatedSchema(uuid=suggestion.uuid),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def apply_enrichment_suggestion(
        self,
        uuid: StdUUID,
        suggestion_uuid: StdUUID,
        payload: IngredientEnrichmentSuggestionActionSchema,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
    ) -> ApiResponse[IngredientEnrichmentSuggestionSchema]:
        """Apply selected fields from an enrichment suggestion."""
        suggestion_service = self._require_suggestion_service()
        try:
            suggestion = await suggestion_service.apply(
                self._to_uuid6(uuid),
                self._to_uuid6(suggestion_uuid),
                fields=payload.fields,
                force=payload.force,
            )
        except IngredientEnrichmentSuggestionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return success_response(
            IngredientEnrichmentSuggestionSchema.model_validate(suggestion),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    async def reject_enrichment_suggestion(
        self,
        uuid: StdUUID,
        suggestion_uuid: StdUUID,
        duration_ms: Annotated[float, Depends(get_duration_ms)],
        payload: IngredientEnrichmentSuggestionActionSchema | None = None,
    ) -> ApiResponse[IngredientEnrichmentSuggestionSchema]:
        """Reject an enrichment suggestion."""
        suggestion_service = self._require_suggestion_service()
        try:
            suggestion = await suggestion_service.reject(
                self._to_uuid6(uuid),
                self._to_uuid6(suggestion_uuid),
                fields=payload.fields if payload is not None else None,
            )
        except IngredientEnrichmentSuggestionError as exc:
            status_code = 404 if "not found" in str(exc).lower() else 409
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        return success_response(
            IngredientEnrichmentSuggestionSchema.model_validate(suggestion),
            metadata=ResponseMetadata(duration_ms=int(duration_ms)),
        )

    def _require_suggestion_service(self) -> IngredientEnrichmentSuggestionService:
        if self._suggestion_service is None:
            raise HTTPException(
                status_code=503,
                detail="Ingredient enrichment suggestions are not available",
            )
        return self._suggestion_service
