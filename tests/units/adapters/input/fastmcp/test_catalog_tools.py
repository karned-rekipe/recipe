import json
from unittest.mock import AsyncMock, patch

import fastmcp
import pytest
from adapters.input.fastmcp.tools import (
    EquipmentMCP,
    IngredientGroupMCP,
    IngredientMCP,
    IngredientRayonMCP,
    TagMCP,
)
from adapters.output.memory.repositories.equipment_repository import (
    InMemoryEquipmentRepository,
)
from adapters.output.memory.repositories.ingredient_enrichment_suggestion_repository import (
    InMemoryIngredientEnrichmentSuggestionRepository,
)
from adapters.output.memory.repositories.ingredient_group_repository import (
    InMemoryIngredientGroupRepository,
)
from adapters.output.memory.repositories.ingredient_rayon_repository import (
    InMemoryIngredientRayonRepository,
)
from adapters.output.memory.repositories.ingredient_repository import (
    InMemoryIngredientRepository,
)
from adapters.output.memory.repositories.tag_repository import InMemoryTagRepository
from application.services.equipment_service import EquipmentService
from application.services.ingredient_enrichment_suggestion_service import (
    IngredientEnrichmentSuggestionService,
)
from application.services.ingredient_group_service import IngredientGroupService
from application.services.ingredient_rayon_service import IngredientRayonService
from application.services.ingredient_service import IngredientService
from application.services.tag_service import TagService
from domain.models.generated_image import GeneratedImage
from domain.models.ingredient import Ingredient
from domain.models.ingredient_ai_enrichment import IngredientAIEnrichment
from domain.models.ingredient_image_generation import IngredientImageGeneration
from domain.models.ingredient_rayon import IngredientRayon
from domain.ports.output.ingredient_image_generation_agent import (
    IngredientImageGenerationAgent,
)
from domain.ports.output.image_generator import ImageGenerator


class FakeRecipeService:
    async def is_ingredient_used(self, uuid) -> bool:
        return False

    async def is_equipment_used(self, uuid) -> bool:
        return False

    async def is_tag_used(self, uuid) -> bool:
        return False

    async def find_page_filtered_hydrated(self, **kwargs) -> tuple[list, int]:
        return [], 0

    async def replace_equipment_reference(self, source_uuid, target_uuid) -> int:
        return 1

    async def replace_ingredient_reference(self, source_uuid, target_uuid) -> int:
        return 1


@pytest.fixture
def mcp_app() -> fastmcp.FastMCP:
    return fastmcp.FastMCP("test")


@pytest.fixture
def image_generator():
    generator = AsyncMock(spec=ImageGenerator)
    generator.generate.return_value = GeneratedImage.model_validate(
        {
            "image": {
                "bucket": "equipment",
                "key": "equipment/four/main/image.png",
                "url": "/api/media/v1/buckets/equipment/objects/equipment/four/main/image.png",
                "content_type": "image/png",
                "size_bytes": 42,
            },
            "provider": "test",
        }
    )
    return generator


@pytest.fixture
def ingredient_image_agent():
    agent = AsyncMock(spec=IngredientImageGenerationAgent)

    async def generate(*, ingredient_uuid: str):
        return IngredientImageGeneration(
            run_uuid="run-1",
            ingredient_uuid=ingredient_uuid,
            suggestion_uuid="suggestion-1",
            status="success",
            completeness_score=25,
            missing_fields=["media_profile"],
            proposed_fields=["media_profile"],
        )

    agent.generate.side_effect = generate

    async def complete(*, ingredient_uuid: str):
        return IngredientAIEnrichment(
            run_uuid="completion-run-1",
            ingredient_uuid=ingredient_uuid,
            suggestion_uuid="completion-suggestion-1",
            status="success",
            completeness_score=25,
            missing_fields=["media_profile", "nutrition_profile"],
            proposed_fields=["media_profile", "nutrition_profile"],
            image_generated=True,
        )

    agent.complete.side_effect = complete
    return agent


@pytest.fixture
async def client(
    logger, mcp_app: fastmcp.FastMCP, image_generator, ingredient_image_agent
):
    recipe_service = FakeRecipeService()
    with (
        patch(
            "adapters.input.fastmcp.tools.equipment_tools.inject_tenant_uri",
            new=AsyncMock(),
        ),
        patch(
            "adapters.input.fastmcp.tools.tag_tools.inject_tenant_uri", new=AsyncMock()
        ),
        patch(
            "adapters.input.fastmcp.tools.ingredient_setting_tools.inject_tenant_uri",
            new=AsyncMock(),
        ),
        patch(
            "adapters.input.fastmcp.tools.ingredient_tools.inject_tenant_uri",
            new=AsyncMock(),
        ),
    ):
        EquipmentMCP(
            EquipmentService(
                InMemoryEquipmentRepository(),
                logger,
                image_generator=image_generator,
            ),
            logger,
            mcp_app,
            recipe_service,
        )
        TagMCP(
            TagService(InMemoryTagRepository(), logger), logger, mcp_app, recipe_service
        )
        ingredient_repository = InMemoryIngredientRepository()
        ingredient_service = IngredientService(
            ingredient_repository,
            logger,
            image_generation_agent=ingredient_image_agent,
        )
        suggestion_service = IngredientEnrichmentSuggestionService(
            InMemoryIngredientEnrichmentSuggestionRepository(),
            ingredient_repository,
            logger,
        )
        IngredientMCP(
            ingredient_service,
            logger,
            mcp_app,
            recipe_service,
            suggestion_service,
        )
        IngredientGroupMCP(
            IngredientGroupService(InMemoryIngredientGroupRepository(), logger),
            logger,
            mcp_app,
        )
        IngredientRayonMCP(
            IngredientRayonService(InMemoryIngredientRayonRepository(), logger),
            logger,
            mcp_app,
        )
        async with fastmcp.Client(mcp_app) as fastmcp_client:
            yield fastmcp_client


@pytest.fixture
async def assignment_mcp(logger):
    mcp = fastmcp.FastMCP("assignment-test")
    ingredient_repository = InMemoryIngredientRepository()
    rayon_repository = InMemoryIngredientRayonRepository()
    rayon_service = IngredientRayonService(rayon_repository, logger)
    ingredient_service = IngredientService(
        ingredient_repository,
        logger,
        rayon_repository=rayon_repository,
    )
    rayon = await rayon_service.create(IngredientRayon(name="Epicerie fine"))
    enriched = await ingredient_service.create(
        Ingredient.model_validate(
            {
                "name": "Poivre noir",
                "main_supplier_uuid": "01951234-5678-7abc-def0-000000000401",
                "secondary_supplier_uuids": ["01951234-5678-7abc-def0-000000000402"],
                "media_profile": {
                    "main_image_uri": "https://media.test/poivre.png",
                    "image_status": "uploaded",
                    "source": "manual",
                    "validated": True,
                },
                "seasonality_profile": {
                    "availability_type": "year_round",
                    "validated": True,
                },
                "nutrition_profile": {
                    "kcal_per_100g": 251,
                    "nutri_score": "B",
                    "validated": True,
                },
                "allergen_profile": {
                    "allergens": [{"code": "mustard", "presence": "may_contain"}],
                    "validated": True,
                },
                "unit_profile": {"reference_unit": "g", "allowed_units": ["g", "cac"]},
                "package_profiles": [
                    {
                        "label": "Pot 50 g",
                        "package_unit": "custom",
                        "net_quantity": 50,
                        "net_unit": "g",
                    }
                ],
                "substitution_profile": {
                    "default_policy": "substitutable",
                    "substitute_ingredient_uuids": [
                        "01951234-5678-7abc-def0-000000000403"
                    ],
                },
                "enrichment_profile": {"completeness_score": 95, "status": "validated"},
            }
        )
    )
    second = await ingredient_service.create(Ingredient(name="Cumin"))

    with (
        patch(
            "adapters.input.fastmcp.tools.ingredient_setting_tools.inject_tenant_uri",
            new=AsyncMock(),
        ),
        patch(
            "adapters.input.fastmcp.tools.ingredient_tools.inject_tenant_uri",
            new=AsyncMock(),
        ),
    ):
        IngredientMCP(
            ingredient_service,
            logger,
            mcp,
            FakeRecipeService(),
        )
        IngredientRayonMCP(rayon_service, logger, mcp, ingredient_service)
        async with fastmcp.Client(mcp) as fastmcp_client:
            yield fastmcp_client, ingredient_service, enriched, second, rayon, mcp


def _data(result) -> dict | list | None:
    if not result.content:
        return result.data
    return json.loads(result.content[0].text)


async def test_equipment_mcp_crud_and_duplicates(client) -> None:
    created = _data(
        await client.call_tool(
            "create_equipment", {"name": "Four", "description": "Chaleur tournante"}
        )
    )
    duplicate = _data(await client.call_tool("create_equipment", {"name": "four"}))

    fetched = _data(await client.call_tool("get_equipment", {"uuid": created["uuid"]}))
    listed = _data(await client.call_tool("list_equipment", {"name": "four"}))
    duplicated = _data(
        await client.call_tool("duplicate_equipment", {"uuid": created["uuid"]})
    )
    duplicate_groups = _data(await client.call_tool("list_equipment_duplicates", {}))

    await client.call_tool(
        "update_equipment", {"uuid": created["uuid"], "name": "Four vapeur"}
    )
    updated = _data(await client.call_tool("get_equipment", {"uuid": created["uuid"]}))
    recipes = _data(
        await client.call_tool("list_recipes_for_equipment", {"uuid": created["uuid"]})
    )
    merge_result = _data(
        await client.call_tool(
            "merge_equipment_duplicates",
            {"target_uuid": created["uuid"], "duplicate_uuids": [duplicate["uuid"]]},
        )
    )
    await client.call_tool("delete_equipment", {"uuid": duplicated["uuid"]})

    assert fetched["name"] == "Four"
    assert len(listed) >= 2
    assert duplicate_groups
    assert updated["name"] == "Four vapeur"
    assert recipes == []
    assert merge_result["deleted_count"] == 1


async def test_equipment_mcp_generates_and_attaches_image(
    client, image_generator
) -> None:
    created = _data(await client.call_tool("create_equipment", {"name": "Fouet"}))

    result = _data(
        await client.call_tool(
            "generate_equipment_image",
            {"uuid": created["uuid"]},
        )
    )

    assert result["equipment"]["main_image"] == result["image"]["url"]
    call = image_generator.generate.await_args.kwargs
    assert "Fouet" in call["brief"]
    assert call["bucket"] == "equipment"
    assert call["object_prefix"] == f"equipment/{created['uuid']}/main"


async def test_tag_mcp_crud(client) -> None:
    created = _data(
        await client.call_tool(
            "create_tag", {"name": "Express", "category": "other", "color": "#333333"}
        )
    )

    fetched = _data(await client.call_tool("get_tag", {"uuid": created["uuid"]}))
    listed = _data(await client.call_tool("list_tags", {"name": "press"}))
    recipes = _data(
        await client.call_tool("list_recipes_for_tag", {"uuid": created["uuid"]})
    )
    await client.call_tool("delete_tag", {"uuid": created["uuid"]})
    missing = _data(await client.call_tool("get_tag", {"uuid": created["uuid"]}))

    assert fetched["name"] == "Express"
    assert len(listed) == 1
    assert recipes == []
    assert missing is None


async def test_ingredient_group_and_rayon_mcp_crud(client) -> None:
    group = _data(
        await client.call_tool("create_ingredient_group", {"name": "Legumes"})
    )
    rayon = _data(await client.call_tool("create_ingredient_rayon", {"name": "Frais"}))

    groups = _data(await client.call_tool("list_ingredient_groups", {"name": "leg"}))
    rayons = _data(await client.call_tool("list_ingredient_rayons", {"name": "fra"}))
    await client.call_tool("delete_ingredient_group", {"uuid": group["uuid"]})
    await client.call_tool("delete_ingredient_rayon", {"uuid": rayon["uuid"]})

    assert groups[0]["name"] == "Legumes"
    assert rayons[0]["name"] == "Frais"


async def test_ingredient_mcp_v5_tools(client) -> None:
    created = _data(
        await client.call_tool(
            "create_ingredient",
            {
                "name": "Tomate",
                "unit": "g",
                "quantity": 100,
                "season_months": {"7": 3, "8": 3},
            },
        )
    )
    duplicate = _data(
        await client.call_tool("create_ingredient", {"name": "tomate", "unit": "g"})
    )

    fetched = _data(await client.call_tool("get_ingredient", {"uuid": created["uuid"]}))
    listed = _data(await client.call_tool("list_ingredients", {"name": "tom"}))
    units = _data(await client.call_tool("list_units", {}))
    converted = _data(
        await client.call_tool(
            "convert_ingredient_unit",
            {
                "ingredient_uuid": created["uuid"],
                "quantity": 1.5,
                "from_unit": "kg",
                "to_unit": "g",
            },
        )
    )
    cloned = _data(
        await client.call_tool("duplicate_ingredient", {"uuid": created["uuid"]})
    )
    recipes = _data(
        await client.call_tool("list_recipes_for_ingredient", {"uuid": created["uuid"]})
    )
    duplicate_groups = _data(await client.call_tool("list_ingredient_duplicates", {}))
    merge_result = _data(
        await client.call_tool(
            "merge_ingredient_duplicates",
            {"target_uuid": created["uuid"], "duplicate_uuids": [duplicate["uuid"]]},
        )
    )
    suggestion = _data(
        await client.call_tool(
            "create_ingredient_enrichment_suggestion",
            {
                "ingredient_uuid": created["uuid"],
                "run_uuid": "019ab73e-ff10-741c-9f01-51414e165ed7",
                "proposed_patch": {"media_profile": {"image_status": "missing"}},
                "field_confidences": {"media_profile": 0.1},
                "field_sources": {"media_profile": "ai"},
                "reasoning_summary": "test",
            },
        )
    )
    suggestions = _data(
        await client.call_tool(
            "list_ingredient_enrichment_suggestions",
            {"ingredient_uuid": created["uuid"]},
        )
    )
    applied = _data(
        await client.call_tool(
            "apply_ingredient_enrichment_suggestion",
            {
                "ingredient_uuid": created["uuid"],
                "suggestion_uuid": suggestion["uuid"],
                "fields": ["media_profile"],
            },
        )
    )
    rejected_suggestion = _data(
        await client.call_tool(
            "create_ingredient_enrichment_suggestion",
            {
                "ingredient_uuid": created["uuid"],
                "run_uuid": "019ab73e-ff10-741c-9f01-51414e165ed7",
                "proposed_patch": {"nutrition_profile": {"nutri_score": "unknown"}},
                "reasoning_summary": "test",
            },
        )
    )
    rejected = _data(
        await client.call_tool(
            "reject_ingredient_enrichment_suggestion",
            {
                "ingredient_uuid": created["uuid"],
                "suggestion_uuid": rejected_suggestion["uuid"],
                "fields": ["nutrition_profile"],
            },
        )
    )
    await client.call_tool("delete_ingredient", {"uuid": cloned["uuid"]})

    assert fetched["name"] == "Tomate"
    assert len(listed) >= 2
    assert any(unit["code"] == "kg" for unit in units)
    assert converted["converted_quantity"] == 1500
    assert recipes == []
    assert duplicate_groups
    assert merge_result["deleted_count"] == 1
    assert suggestions[0]["uuid"] == suggestion["uuid"]
    assert applied["status"] == "applied"
    assert rejected["status"] == "rejected"


async def test_ingredient_assignment_patch_is_scoped_hydrated_and_preserves_v5(
    assignment_mcp,
) -> None:
    client, service, ingredient, _, rayon, mcp = assignment_mcp
    before = ingredient.model_dump(mode="json")

    result = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignment",
            {
                "ingredient_uuid": str(ingredient.uuid),
                "patch": {"rayon_uuid": str(rayon.uuid)},
                "expected_version": 1,
            },
        )
    )
    reread = await service.read(ingredient.uuid)
    tool = await mcp._local_provider.get_tool("patch_ingredient_catalog_assignment")

    assert result["status"] == "applied"
    assert result["changed_fields"] == ["rayon_uuid"]
    assert result["version"] == 2
    assert result["ingredient"]["rayon"]["name"] == "Epicerie fine"
    assert reread is not None
    assert reread.main_supplier_uuid == ingredient.main_supplier_uuid
    assert reread.secondary_supplier_uuids == ingredient.secondary_supplier_uuids
    for field_name in (
        "media_profile",
        "seasonality_profile",
        "nutrition_profile",
        "allergen_profile",
        "unit_profile",
        "package_profiles",
        "substitution_profile",
        "enrichment_profile",
    ):
        assert reread.model_dump(mode="json")[field_name] == before[field_name]
    assert tool is not None
    assert tool.meta["securitySchemes"] == [
        {"type": "oauth2", "scopes": ["recipes:read", "recipes:write"]},
    ]


async def test_ingredient_assignment_batch_dry_run_and_invalid_batch_do_not_write(
    assignment_mcp,
) -> None:
    client, service, ingredient, second, rayon, _ = assignment_mcp
    operations = [
        {
            "ingredient_uuid": str(ingredient.uuid),
            "patch": {"rayon_uuid": str(rayon.uuid)},
            "expected_version": 1,
        },
        {
            "ingredient_uuid": str(second.uuid),
            "patch": {"main_supplier_uuid": "01951234-5678-7abc-def0-000000000411"},
            "expected_version": 1,
        },
    ]

    preview = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {"operations": operations, "dry_run": True},
        )
    )
    invalid = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {
                "operations": [
                    operations[0],
                    {
                        "ingredient_uuid": str(second.uuid),
                        "patch": {"rayon_uuid": "01951234-5678-7abc-def0-000000000499"},
                        "expected_version": 1,
                    },
                ],
                "dry_run": False,
            },
        )
    )

    reread_first = await service.read(ingredient.uuid)
    reread_second = await service.read(second.uuid)
    assert preview["dry_run"] is True
    assert [item["status"] for item in preview["results"]] == ["preview", "preview"]
    assert invalid["aborted_before_write"] is True
    assert invalid["applied_count"] == 0
    assert invalid["results"][1]["status"] == "invalid_reference"
    assert reread_first is not None and reread_first.version == 1
    assert reread_second is not None and reread_second.version == 1


async def test_ingredient_assignment_batch_can_resume_only_failed_items(
    assignment_mcp,
    monkeypatch,
) -> None:
    client, service, ingredient, second, rayon, _ = assignment_mcp
    original_patch = service.patch_catalog_assignment
    concurrent_change_injected = False

    async def patch_with_concurrent_change(
        ingredient_uuid, command, expected_version=None
    ):
        nonlocal concurrent_change_injected
        if ingredient_uuid == second.uuid and not concurrent_change_injected:
            current = await service.read(second.uuid)
            assert current is not None
            await service.update(current.model_copy(update={"name": "Cumin externe"}))
            concurrent_change_injected = True
        return await original_patch(ingredient_uuid, command, expected_version)

    monkeypatch.setattr(
        service, "patch_catalog_assignment", patch_with_concurrent_change
    )
    partial = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {
                "operations": [
                    {
                        "ingredient_uuid": str(ingredient.uuid),
                        "patch": {"rayon_uuid": str(rayon.uuid)},
                        "expected_version": 1,
                    },
                    {
                        "ingredient_uuid": str(second.uuid),
                        "patch": {
                            "main_supplier_uuid": "01951234-5678-7abc-def0-000000000421"
                        },
                        "expected_version": 1,
                    },
                ],
                "dry_run": False,
            },
        )
    )

    monkeypatch.setattr(service, "patch_catalog_assignment", original_patch)
    retry = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {
                "operations": [
                    {
                        "ingredient_uuid": str(second.uuid),
                        "patch": {
                            "main_supplier_uuid": "01951234-5678-7abc-def0-000000000421"
                        },
                        "expected_version": 2,
                    }
                ],
                "dry_run": False,
            },
        )
    )

    reread_first = await service.read(ingredient.uuid)
    reread_second = await service.read(second.uuid)
    assert partial["applied_count"] == 1
    assert partial["error_count"] == 1
    assert [item["status"] for item in partial["results"]] == ["applied", "conflict"]
    assert retry["applied_count"] == 1
    assert retry["error_count"] == 0
    assert reread_first is not None and reread_first.version == 2
    assert reread_second is not None and reread_second.version == 3


async def test_ingredient_assignment_batch_reports_indeterminate_and_not_attempted(
    assignment_mcp,
    monkeypatch,
) -> None:
    client, service, ingredient, second, rayon, _ = assignment_mcp
    third = await service.create(Ingredient(name="Curcuma"))
    original_patch = service.patch_catalog_assignment

    async def patch_with_storage_failure(
        ingredient_uuid, command, expected_version=None
    ):
        if ingredient_uuid == second.uuid:
            raise RuntimeError("storage unavailable")
        return await original_patch(ingredient_uuid, command, expected_version)

    monkeypatch.setattr(service, "patch_catalog_assignment", patch_with_storage_failure)
    result = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {
                "operations": [
                    {
                        "ingredient_uuid": str(ingredient.uuid),
                        "patch": {"rayon_uuid": str(rayon.uuid)},
                        "expected_version": 1,
                    },
                    {
                        "ingredient_uuid": str(second.uuid),
                        "patch": {
                            "main_supplier_uuid": "01951234-5678-7abc-def0-000000000431"
                        },
                        "expected_version": 1,
                    },
                    {
                        "ingredient_uuid": str(third.uuid),
                        "patch": {
                            "main_supplier_uuid": "01951234-5678-7abc-def0-000000000432"
                        },
                        "expected_version": 1,
                    },
                ],
                "dry_run": False,
            },
        )
    )

    reread_first = await service.read(ingredient.uuid)
    reread_second = await service.read(second.uuid)
    reread_third = await service.read(third.uuid)
    assert result["applied_count"] == 1
    assert result["error_count"] == 1
    assert result["indeterminate_count"] == 1
    assert result["not_attempted_count"] == 1
    assert [item["status"] for item in result["results"]] == [
        "applied",
        "indeterminate",
        "not_attempted",
    ]
    assert result["results"][0]["persistence"] == "confirmed"
    assert result["results"][1]["persistence"] == "indeterminate"
    assert result["results"][2]["persistence"] == "not_attempted"
    assert reread_first is not None and reread_first.version == 2
    assert reread_second is not None and reread_second.version == 1
    assert reread_third is not None and reread_third.version == 1


async def test_ingredient_assignment_batch_keeps_confirmed_write_when_hydration_fails(
    assignment_mcp,
    monkeypatch,
) -> None:
    client, service, ingredient, _, rayon, _ = assignment_mcp
    original_hydrate = service.hydrate_ingredient
    hydration_calls = 0

    async def hydrate_with_post_write_failure(item, suggested_media_profile=None):
        nonlocal hydration_calls
        hydration_calls += 1
        if hydration_calls == 2:
            raise RuntimeError("hydration unavailable")
        return await original_hydrate(item, suggested_media_profile)

    monkeypatch.setattr(service, "hydrate_ingredient", hydrate_with_post_write_failure)
    result = _data(
        await client.call_tool(
            "patch_ingredient_catalog_assignments_batch",
            {
                "operations": [
                    {
                        "ingredient_uuid": str(ingredient.uuid),
                        "patch": {"rayon_uuid": str(rayon.uuid)},
                        "expected_version": 1,
                    }
                ],
                "dry_run": False,
            },
        )
    )

    reread = await service.read(ingredient.uuid)
    assert result["applied_count"] == 1
    assert result["error_count"] == 0
    assert result["hydration_error_count"] == 1
    assert result["results"][0]["status"] == "applied"
    assert result["results"][0]["persistence"] == "confirmed"
    assert result["results"][0]["hydration"] == "failed"
    assert result["results"][0]["ingredient"] is None
    assert reread is not None and reread.version == 2


async def test_ingredient_mcp_generates_reviewable_image_suggestion(client) -> None:
    created = _data(await client.call_tool("create_ingredient", {"name": "Carotte"}))

    result = _data(
        await client.call_tool(
            "generate_ingredient_image",
            {"uuid": created["uuid"]},
        )
    )

    assert result["ingredient_uuid"] == created["uuid"]
    assert result["suggestion_uuid"] == "suggestion-1"
    assert result["proposed_fields"] == ["media_profile"]


async def test_ingredient_mcp_completes_data_and_missing_image(client) -> None:
    created = _data(await client.call_tool("create_ingredient", {"name": "Carotte"}))

    result = _data(
        await client.call_tool(
            "complete_ingredient",
            {"uuid": created["uuid"]},
        )
    )

    assert result["ingredient_uuid"] == created["uuid"]
    assert result["suggestion_uuid"] == "completion-suggestion-1"
    assert result["image_generated"] is True
    assert result["proposed_fields"] == ["media_profile", "nutrition_profile"]
