from typing import Annotated
from uuid import UUID as StdUUID

import fastmcp
from pydantic import Field
from uuid6 import UUID

from adapters.input.fastmcp.authorization import (
    DELETE_SCOPE,
    IMAGE_GENERATE_SCOPE,
    WRITE_SCOPE,
    secure_tool,
)
from adapters.input.fastmcp.dependencies import inject_tenant_uri
from adapters.input.schemas.recipe_schema import (
    CountryNormalizationSchema,
    RecipeCreateSchema,
    RecipePatchSchema,
    RecipeSchema,
    RecipeUpdateSchema,
    recipe_create_payload_to_domain,
    recipe_patch_payload_to_domain,
    recipe_update_payload_to_domain,
)
from application.services.recipe_service import RecipeService
from arclith.domain.ports.logger import Logger
from domain.models.country import normalize_country_code
from domain.models.recipe import RecipeStatus


class RecipeMCP:
    def __init__(
        self, service: RecipeService, logger: Logger, mcp: fastmcp.FastMCP
    ) -> None:
        self._service = service
        self._logger = logger
        self._mcp = mcp
        self._register_tools()

    @staticmethod
    def _to_uuid6(uuid: StdUUID) -> UUID:
        return UUID(str(uuid))

    def _register_tools(self) -> None:
        service = self._service
        logger = self._logger
        to_uuid6 = self._to_uuid6

        @secure_tool(self._mcp, WRITE_SCOPE)
        async def create_recipe(
            payload: Annotated[
                dict,
                Field(
                    description="Complete recipe payload with servings, ingredients, equipment, steps, sources, and image URIs.",
                    examples=[
                        {
                            "name": "Houmous maison",
                            "servings": 4,
                            "ingredients": [
                                {
                                    "ingredient_uuid": "01951234-5678-7abc-def0-123456789abc",
                                    "quantity": 400,
                                    "unit": "g",
                                }
                            ],
                            "equipment": [
                                {
                                    "equipment_uuid": "01951234-5678-7abc-def0-123456789abd"
                                }
                            ],
                            "steps": [
                                {
                                    "name": "Mixer",
                                    "description": "Mixer tous les ingredients.",
                                    "rank": 1,
                                    "secondary_images": [],
                                }
                            ],
                        }
                    ],
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Create a complete recipe aggregate.

            The payload is the same complete aggregate expected by the HTTP API.
            Returns the created recipe aggregate.
            """
            await inject_tenant_uri(ctx)
            validated = RecipeCreateSchema.model_validate(payload)
            result = await service.create(recipe_create_payload_to_domain(validated))
            logger.info(
                "✅ Recipe created via MCP", uuid=str(result.uuid), name=result.name
            )
            return RecipeSchema.model_validate(
                await service.hydrate_recipe(result)
            ).model_dump(mode="json")

        @secure_tool(self._mcp)
        async def get_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe to retrieve.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> dict | None:
            """Get a recipe aggregate by its UUID."""
            await inject_tenant_uri(ctx)
            result = await service.read(to_uuid6(StdUUID(uuid)))
            if result is None:
                logger.warning("⚠️ Recipe not found via MCP", uuid=uuid)
                return None
            logger.info("✅ Recipe fetched via MCP", uuid=uuid, name=result.name)
            return RecipeSchema.model_validate(
                await service.hydrate_recipe(result)
            ).model_dump(mode="json")

        @secure_tool(self._mcp)
        async def normalize_origin_country(
            origin_country: Annotated[
                str | None,
                Field(
                    default=None,
                    description="Untrusted country code proposed by an AI model. Unsupported values are ignored.",
                    examples=["FR", "UK", "XK", None],
                ),
            ] = None,
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Normalize an AI country code without blocking a recipe enrichment."""
            await inject_tenant_uri(ctx)
            normalized = normalize_country_code(origin_country)
            submitted = origin_country.strip() if origin_country is not None else ""
            warning = None
            if submitted and normalized is None:
                warning = (
                    f"Le code pays IA {submitted!r} est inconnu ou incompatible ; "
                    "le pays d'origine a été ignoré."
                )
            elif normalized is not None and submitted.upper() != normalized.value:
                warning = f"Le code pays IA {submitted!r} a été normalisé en {normalized.value!r}."
            return CountryNormalizationSchema(
                origin_country=normalized,
                warning=warning,
            ).model_dump(mode="json")

        @secure_tool(self._mcp, WRITE_SCOPE)
        async def update_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe to replace.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            payload: Annotated[
                dict,
                Field(
                    description="Full replacement recipe payload. Omitted collections are replaced with their default values.",
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Replace a recipe aggregate (PUT semantics)."""
            await inject_tenant_uri(ctx)
            existing = await service.read(to_uuid6(StdUUID(uuid)))
            if existing is None:
                logger.warning("⚠️ Recipe not found via MCP (PUT)", uuid=uuid)
                raise KeyError(f"Recipe with uuid {uuid} not found")
            validated = RecipeUpdateSchema.model_validate(payload)
            result = await service.update(
                recipe_update_payload_to_domain(existing, validated)
            )
            logger.info("✅ Recipe updated via MCP", uuid=uuid, name=result.name)
            return RecipeSchema.model_validate(
                await service.hydrate_recipe(result)
            ).model_dump(mode="json")

        @secure_tool(self._mcp, WRITE_SCOPE)
        async def patch_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe to partially update.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            payload: Annotated[
                dict,
                Field(
                    description="Partial recipe payload. Provided collections replace the whole corresponding section.",
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Partially update a recipe aggregate (PATCH semantics)."""
            await inject_tenant_uri(ctx)
            existing = await service.read(to_uuid6(StdUUID(uuid)))
            if existing is None:
                logger.warning("⚠️ Recipe not found via MCP (PATCH)", uuid=uuid)
                raise KeyError(f"Recipe with uuid {uuid} not found")
            validated = RecipePatchSchema.model_validate(payload)
            result = await service.update(
                recipe_patch_payload_to_domain(existing, validated)
            )
            logger.info("✅ Recipe patched via MCP", uuid=uuid, name=result.name)
            return RecipeSchema.model_validate(
                await service.hydrate_recipe(result)
            ).model_dump(mode="json")

        @secure_tool(self._mcp, IMAGE_GENERATE_SCOPE)
        async def generate_recipe_image(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe whose main image must be generated.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            replace_existing: Annotated[
                bool,
                Field(
                    default=False,
                    description="Allow replacement when the recipe already has a main image.",
                ),
            ] = False,
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Generate, store, and attach a recipe main image through the media service."""
            await inject_tenant_uri(ctx)
            recipe, generated = await service.generate_main_image(
                to_uuid6(StdUUID(uuid)),
                replace_existing=replace_existing,
            )
            hydrated = await service.hydrate_recipe(recipe)
            logger.info(
                "✅ Recipe image generated via MCP",
                uuid=uuid,
                provider=generated.provider,
                image_url=generated.image.url,
            )
            return {
                "recipe": RecipeSchema.model_validate(hydrated).model_dump(mode="json"),
                **generated.model_dump(mode="json"),
            }

        @secure_tool(self._mcp, WRITE_SCOPE, IMAGE_GENERATE_SCOPE)
        async def ai_enrich_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the existing recipe to enrich in place.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            generate_image: Annotated[
                bool,
                Field(
                    default=True,
                    description="Generate a main image when the recipe does not already have one.",
                ),
            ] = True,
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Enrich and reorganize an existing recipe through the internal AI agent."""
            await inject_tenant_uri(ctx)
            recipe, result = await service.enrich_with_ai(
                to_uuid6(StdUUID(uuid)),
                generate_image=generate_image,
            )
            hydrated = await service.hydrate_recipe(recipe)
            logger.info(
                "✅ Recipe enriched through internal AI agent via MCP",
                uuid=uuid,
                image_generated=result.image_generated,
            )
            return {
                "recipe": RecipeSchema.model_validate(hydrated).model_dump(mode="json"),
                **result.model_dump(mode="json"),
            }

        @secure_tool(self._mcp, DELETE_SCOPE)
        async def delete_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe to delete.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> None:
            """Soft-delete a recipe aggregate."""
            await inject_tenant_uri(ctx)
            await service.delete(to_uuid6(StdUUID(uuid)))
            logger.info("✅ Recipe deleted via MCP", uuid=uuid)

        @secure_tool(self._mcp)
        async def list_recipes(
            name: Annotated[
                str | None,
                Field(
                    default=None,
                    description="Optional partial name filter, case-insensitive.",
                    examples=["houmous", None],
                ),
            ] = None,
            ingredient_uuid: Annotated[
                str | None,
                Field(
                    default=None,
                    description="Optional ingredient UUID used by the recipe.",
                    examples=["01951234-5678-7abc-def0-123456789abc", None],
                ),
            ] = None,
            equipment_uuid: Annotated[
                str | None,
                Field(
                    default=None,
                    description="Optional equipment UUID used by the recipe.",
                    examples=["01951234-5678-7abc-def0-123456789abd", None],
                ),
            ] = None,
            tag_uuid: Annotated[
                str | None,
                Field(
                    default=None,
                    description="Optional tag UUID assigned to the recipe.",
                    examples=["01951234-5678-7abc-def0-123456789abe", None],
                ),
            ] = None,
            difficulty: Annotated[
                int | None,
                Field(
                    default=None,
                    ge=1,
                    le=5,
                    description="Optional difficulty level from 1 to 5.",
                ),
            ] = None,
            origin_country: Annotated[
                str | None,
                Field(
                    default=None,
                    min_length=2,
                    max_length=2,
                    description="Optional ISO 3166-1 alpha-2 origin country code.",
                    examples=["FR", None],
                ),
            ] = None,
            price: Annotated[
                int | None,
                Field(
                    default=None,
                    ge=1,
                    le=5,
                    description="Optional price level from 1 to 5.",
                ),
            ] = None,
            favorite: Annotated[
                bool | None,
                Field(default=None, description="Optional favorite-state filter."),
            ] = None,
            season_month: Annotated[
                int | None,
                Field(
                    default=None,
                    ge=1,
                    le=12,
                    description="Optional month with a positive seasonality score.",
                ),
            ] = None,
            status: Annotated[
                RecipeStatus | None,
                Field(
                    default=None,
                    description="Optional lifecycle status: draft, active, or archived.",
                ),
            ] = None,
            meal_planner_eligible: Annotated[
                bool | None,
                Field(
                    default=None,
                    description="When true, return only active recipes with ingredients.",
                ),
            ] = None,
            has_main_image: Annotated[
                bool | None,
                Field(
                    default=None,
                    description=(
                        "Filter on the main image. Set to false to list recipes that need an image; "
                        "missing, null, empty, and whitespace-only values are treated as no image."
                    ),
                ),
            ] = None,
            offset: Annotated[
                int,
                Field(
                    default=0, ge=0, description="Number of matching recipes to skip."
                ),
            ] = 0,
            limit: Annotated[
                int | None,
                Field(
                    default=None,
                    ge=1,
                    le=200,
                    description="Maximum number of recipes to return.",
                ),
            ] = None,
            paginated: Annotated[
                bool,
                Field(
                    default=False,
                    description=(
                        "Return items with total, offset and limit metadata instead "
                        "of the backward-compatible bare list."
                    ),
                ),
            ] = False,
            ctx: fastmcp.Context | None = None,
        ) -> list[dict] | dict:
            """List non-deleted recipe aggregates using optional filters.

            Set has_main_image to false to find recipes that need an image.
            Filters are combined with AND semantics. The return type remains a
            list for backward compatibility with existing MCP consumers.
            """
            await inject_tenant_uri(ctx)
            hydrated, total = await service.find_page_filtered_hydrated(
                name=name,
                ingredient_uuid=to_uuid6(StdUUID(ingredient_uuid))
                if ingredient_uuid
                else None,
                equipment_uuid=to_uuid6(StdUUID(equipment_uuid))
                if equipment_uuid
                else None,
                tag_uuid=to_uuid6(StdUUID(tag_uuid)) if tag_uuid else None,
                difficulty=difficulty,
                origin_country=origin_country.upper() if origin_country else None,
                price=price,
                favorite=favorite,
                season_month=season_month,
                status=status,
                meal_planner_eligible=meal_planner_eligible,
                has_main_image=has_main_image,
                offset=offset,
                limit=limit,
            )
            logger.info(
                "✅ Recipes listed via MCP",
                count=len(hydrated),
                total=total,
                name=name,
                has_main_image=has_main_image,
                offset=offset,
                limit=limit,
            )
            items = [
                RecipeSchema.model_validate(i).model_dump(mode="json") for i in hydrated
            ]
            if paginated:
                return {
                    "items": items,
                    "total": total,
                    "offset": offset,
                    "limit": limit,
                }
            return items

        @secure_tool(self._mcp, WRITE_SCOPE)
        async def duplicate_recipe(
            uuid: Annotated[
                str,
                Field(
                    description="UUID (UUIDv7) of the recipe to duplicate.",
                    examples=["01951234-5678-7abc-def0-123456789abc"],
                ),
            ],
            ctx: fastmcp.Context | None = None,
        ) -> dict:
            """Duplicate a recipe aggregate, assigning it a new UUID."""
            await inject_tenant_uri(ctx)
            result = await service.duplicate(to_uuid6(StdUUID(uuid)))
            logger.info(
                "✅ Recipe duplicated via MCP",
                source_uuid=uuid,
                new_uuid=str(result.uuid),
            )
            return RecipeSchema.model_validate(
                await service.hydrate_recipe(result)
            ).model_dump(mode="json")
