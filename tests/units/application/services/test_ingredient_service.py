import pytest
from unittest.mock import AsyncMock

from adapters.output.memory.repositories.ingredient_repository import InMemoryIngredientRepository
from adapters.output.memory.repositories.ingredient_rayon_repository import InMemoryIngredientRayonRepository
from application.commands import IngredientCatalogAssignmentPatchCommand
from application.services.ingredient_service import (
    IngredientCatalogAssignmentNotFoundError,
    IngredientCatalogAssignmentVersionConflictError,
    IngredientImageGenerationUnavailableError,
    IngredientReferenceError,
    IngredientService,
)
from domain.models.ingredient import Ingredient
from domain.models.ingredient_ai_enrichment import IngredientAIEnrichment
from domain.models.ingredient_image_generation import IngredientImageGeneration
from domain.models.ingredient_rayon import IngredientRayon
from domain.ports.output.ingredient_image_generation_agent import IngredientImageGenerationAgent

GROUP_UUID = "01951234-5678-7abc-def0-000000000201"
RAYON_UUID = "01951234-5678-7abc-def0-000000000202"


@pytest.fixture
def ingredient_repo():
    return InMemoryIngredientRepository()


@pytest.fixture
def service(ingredient_repo, logger):
    return IngredientService(ingredient_repo, logger)


async def test_create_and_read(service):
    ingredient = await service.create(Ingredient(name="Tomate"))
    found = await service.read(ingredient.uuid)
    assert found is not None
    assert found.name == "Tomate"


async def test_create_with_all_fields(service):
    ingredient = await service.create(Ingredient(
        name="Tomate",
        rayon_uuid=RAYON_UUID,
        group_uuid=GROUP_UUID,
        green_score=80,
        unit="g",
        quantity=100.0,
        season_months={7: 3, 8: 3},
    ))
    found = await service.read(ingredient.uuid)
    assert found is not None
    assert str(found.rayon_uuid) == RAYON_UUID
    assert found.season_months == {7: 3, 8: 3}


async def test_update(service):
    ingredient = await service.create(Ingredient(name="Tomate"))
    updated = await service.update(ingredient.model_copy(update={"name": "Tomate cerise"}))
    assert updated.name == "Tomate cerise"
    assert updated.version == 2


async def test_patch_catalog_assignment_preserves_all_v5_profiles(logger):
    rayon_repository = InMemoryIngredientRayonRepository()
    rayon = await rayon_repository.create(IngredientRayon(name="Epicerie fine"))
    repository = InMemoryIngredientRepository()
    service = IngredientService(
        repository,
        logger,
        rayon_repository=rayon_repository,
    )
    ingredient = await service.create(Ingredient.model_validate({
        "name": "Poivre noir",
        "main_supplier_uuid": "01951234-5678-7abc-def0-000000000221",
        "secondary_supplier_uuids": ["01951234-5678-7abc-def0-000000000222"],
        "media_profile": {
            "main_image_uri": "https://media.test/poivre.png",
            "image_status": "uploaded",
            "source": "manual",
            "validated": True,
        },
        "seasonality_profile": {
            "availability_type": "year_round",
            "source": "manual",
            "validated": True,
        },
        "nutrition_profile": {
            "kcal_per_100g": 251,
            "nutri_score": "B",
            "source": "ciqual",
            "validated": True,
        },
        "sustainability_profile": {
            "carbon_kg_co2e_per_kg": 2.4,
            "source": "manual",
            "validated": True,
        },
        "allergen_profile": {
            "allergens": [{"code": "mustard", "presence": "may_contain"}],
            "source": "manual",
            "validated": True,
        },
        "unit_profile": {
            "reference_unit": "g",
            "allowed_units": ["g", "cac"],
        },
        "package_profiles": [{
            "label": "Pot 50 g",
            "package_unit": "custom",
            "net_quantity": 50,
            "net_unit": "g",
            "source": "supplier",
            "validated": True,
        }],
        "substitution_profile": {
            "default_policy": "substitutable",
            "substitute_ingredient_uuids": ["01951234-5678-7abc-def0-000000000223"],
            "source": "manual",
            "validated": True,
        },
        "enrichment_profile": {
            "completeness_score": 95,
            "status": "validated",
            "validated_fields": ["nutrition_profile", "unit_profile"],
        },
    }))
    preserved_fields = (
        "media_profile",
        "seasonality_profile",
        "nutrition_profile",
        "sustainability_profile",
        "allergen_profile",
        "unit_profile",
        "package_profiles",
        "substitution_profile",
        "enrichment_profile",
    )
    before = ingredient.model_dump(mode="json")

    updated, changed_fields = await service.patch_catalog_assignment(
        ingredient.uuid,
        IngredientCatalogAssignmentPatchCommand(rayon_uuid=rayon.uuid),
        expected_version=1,
    )
    reread = await service.read(ingredient.uuid)

    assert reread is not None
    assert changed_fields == ("rayon_uuid",)
    assert reread.rayon_uuid == rayon.uuid
    assert reread.main_supplier_uuid == ingredient.main_supplier_uuid
    assert reread.secondary_supplier_uuids == ingredient.secondary_supplier_uuids
    assert updated.version == 2
    for field_name in preserved_fields:
        assert reread.model_dump(mode="json")[field_name] == before[field_name]


async def test_patch_catalog_assignment_supports_null_empty_and_omission(service):
    ingredient = await service.create(Ingredient(
        name="Cumin",
        main_supplier_uuid="01951234-5678-7abc-def0-000000000231",
        secondary_supplier_uuids=["01951234-5678-7abc-def0-000000000232"],
    ))

    without_main, _ = await service.patch_catalog_assignment(
        ingredient.uuid,
        IngredientCatalogAssignmentPatchCommand(main_supplier_uuid=None),
        expected_version=1,
    )
    without_secondary, _ = await service.patch_catalog_assignment(
        ingredient.uuid,
        IngredientCatalogAssignmentPatchCommand(secondary_supplier_uuids=[]),
        expected_version=2,
    )

    assert without_main.main_supplier_uuid is None
    assert without_main.secondary_supplier_uuids == ingredient.secondary_supplier_uuids
    assert without_secondary.main_supplier_uuid is None
    assert without_secondary.secondary_supplier_uuids == []


async def test_patch_catalog_assignment_rejects_stale_version_without_write(service):
    ingredient = await service.create(Ingredient(name="Paprika"))

    with pytest.raises(
        IngredientCatalogAssignmentVersionConflictError,
        match="expected v2, current v1",
    ):
        await service.patch_catalog_assignment(
            ingredient.uuid,
            IngredientCatalogAssignmentPatchCommand(main_supplier_uuid=None),
            expected_version=2,
        )

    reread = await service.read(ingredient.uuid)
    assert reread is not None
    assert reread.version == 1


async def test_patch_catalog_assignment_rejects_missing_ingredient_and_unknown_rayon(logger):
    rayon_repository = InMemoryIngredientRayonRepository()
    service = IngredientService(
        InMemoryIngredientRepository(),
        logger,
        rayon_repository=rayon_repository,
    )
    missing_uuid = Ingredient(name="Missing").uuid

    with pytest.raises(IngredientCatalogAssignmentNotFoundError):
        await service.patch_catalog_assignment(
            missing_uuid,
            IngredientCatalogAssignmentPatchCommand(main_supplier_uuid=None),
        )

    ingredient = await service.create(Ingredient(name="Cardamome"))
    with pytest.raises(IngredientReferenceError, match="Unknown ingredient rayon UUID"):
        await service.patch_catalog_assignment(
            ingredient.uuid,
            IngredientCatalogAssignmentPatchCommand(
                rayon_uuid="01951234-5678-7abc-def0-000000000299"
            ),
        )


async def test_delete_hides_from_read(service):
    ingredient = await service.create(Ingredient(name="Sel"))
    await service.delete(ingredient.uuid)
    assert await service.read(ingredient.uuid) is None


async def test_find_all(service):
    await service.create(Ingredient(name="Tomate"))
    await service.create(Ingredient(name="Carotte"))
    result = await service.find_all()
    assert len(result) == 2


async def test_find_by_name(service):
    await service.create(Ingredient(name="Tomate cerise"))
    await service.create(Ingredient(name="Carotte"))
    result = await service.find_by_name("tomate")
    assert len(result) == 1
    assert result[0].name == "Tomate cerise"


async def test_duplicate(service):
    ingredient = await service.create(Ingredient(name="Tomate", season_months={7: 3}))
    clone = await service.duplicate(ingredient.uuid)
    assert clone.uuid != ingredient.uuid
    assert clone.name == ingredient.name
    assert clone.season_months == ingredient.season_months


async def test_find_page_filtered_no_filter(service):
    await service.create(Ingredient(name="Tomate"))
    await service.create(Ingredient(name="Carotte"))
    items, total = await service.find_page_filtered(offset=0, limit=10)
    assert total == 2
    assert len(items) == 2


async def test_find_page_filtered_with_name(service):
    await service.create(Ingredient(name="Tomate cerise"))
    await service.create(Ingredient(name="Carotte"))
    items, total = await service.find_page_filtered(name="tomate", offset=0, limit=10)
    assert total == 1
    assert items[0].name == "Tomate cerise"


async def test_convert_unit_uses_global_registry(service):
    ingredient = await service.create(Ingredient(name="Farine"))

    result = await service.convert_unit(ingredient.uuid, 1.5, "kg", "g")

    assert result["converted_quantity"] == 1500
    assert result["source"] == "global"


async def test_list_units_contains_shopping_purchase_units(service):
    units = await service.list_units()
    codes = {unit["code"] for unit in units}

    assert {"paquet", "boite", "bouteille", "barquette"}.issubset(codes)


async def test_generate_main_image_suggestion_uses_internal_agent(ingredient_repo, logger):
    agent = AsyncMock(spec=IngredientImageGenerationAgent)
    service = IngredientService(
        ingredient_repo,
        logger,
        image_generation_agent=agent,
    )
    ingredient = await service.create(Ingredient(name="Carotte"))
    agent.generate.return_value = IngredientImageGeneration(
        run_uuid="01951234-5678-7abc-def0-000000000301",
        ingredient_uuid=str(ingredient.uuid),
        suggestion_uuid="01951234-5678-7abc-def0-000000000302",
        status="success",
        completeness_score=25,
        missing_fields=["media_profile"],
        proposed_fields=["media_profile"],
    )

    result = await service.generate_main_image_suggestion(ingredient.uuid)

    assert result.suggestion_uuid == "01951234-5678-7abc-def0-000000000302"
    agent.generate.assert_awaited_once_with(ingredient_uuid=str(ingredient.uuid))


async def test_generate_main_image_suggestion_requires_configured_agent(
    ingredient_repo,
    logger,
):
    service = IngredientService(ingredient_repo, logger)
    ingredient = await service.create(Ingredient(name="Carotte"))

    with pytest.raises(IngredientImageGenerationUnavailableError):
        await service.generate_main_image_suggestion(ingredient.uuid)


async def test_complete_with_ai_uses_internal_agent(ingredient_repo, logger):
    agent = AsyncMock(spec=IngredientImageGenerationAgent)
    service = IngredientService(
        ingredient_repo,
        logger,
        enrichment_agent=agent,
    )
    ingredient = await service.create(Ingredient(name="Carotte"))
    agent.complete.return_value = IngredientAIEnrichment(
        run_uuid="01951234-5678-7abc-def0-000000000311",
        ingredient_uuid=str(ingredient.uuid),
        suggestion_uuid="01951234-5678-7abc-def0-000000000312",
        status="success",
        completeness_score=25,
        missing_fields=["media_profile", "nutrition_profile"],
        proposed_fields=["media_profile", "nutrition_profile"],
        image_generated=True,
    )

    result = await service.complete_with_ai(ingredient.uuid)

    assert result.image_generated is True
    agent.complete.assert_awaited_once_with(ingredient_uuid=str(ingredient.uuid))


async def test_generate_main_image_suggestion_rejects_mismatched_result(
    ingredient_repo,
    logger,
):
    agent = AsyncMock(spec=IngredientImageGenerationAgent)
    service = IngredientService(
        ingredient_repo,
        logger,
        image_generation_agent=agent,
    )
    ingredient = await service.create(Ingredient(name="Carotte"))
    agent.generate.return_value = IngredientImageGeneration(
        run_uuid="01951234-5678-7abc-def0-000000000301",
        ingredient_uuid="01951234-5678-7abc-def0-000000000399",
        suggestion_uuid="01951234-5678-7abc-def0-000000000302",
        status="success",
        completeness_score=25,
        missing_fields=["media_profile"],
        proposed_fields=["media_profile"],
    )

    with pytest.raises(RuntimeError, match="another ingredient"):
        await service.generate_main_image_suggestion(ingredient.uuid)
