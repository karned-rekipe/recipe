import pytest
from domain.models.recipe import Recipe, RecipeQualityStatus, RecipeStatus
from domain.models.step import Step


def test_valid_recipe():
    i = Recipe(name="Farine")
    assert i.name == "Farine"


def test_name_stripped():
    i = Recipe(name="  Sel fin  ")
    assert i.name == "Sel fin"


def test_subtitle_is_optional_and_normalized():
    recipe = Recipe(name="Tourbillon", subtitle="  Tarte citron meringuée  ")

    assert recipe.subtitle == "Tarte citron meringuée"
    assert Recipe(name="Tourbillon", subtitle="   ").subtitle is None


def test_empty_name_raises():
    with pytest.raises(Exception):
        Recipe(name="")


def test_blank_name_raises():
    with pytest.raises(Exception):
        Recipe(name="   ")



def test_inherits_entity_fields():
    from uuid6 import UUID
    i = Recipe(name="Sel")
    assert isinstance(i.uuid, UUID)
    assert i.version == 1
    assert not i.is_deleted


def test_model_copy_update():
    i = Recipe(name="Farine")
    copy = i.model_copy(update={"name": "Farine complète"})
    assert copy.name == "Farine complète"
    assert copy.uuid == i.uuid


def test_defaults_are_migration_ready():
    recipe = Recipe(name="Farine")
    assert recipe.favorite is False
    assert recipe.status == RecipeStatus.active
    assert recipe.quality_status == RecipeQualityStatus.structured
    assert recipe.legacy_id is None
    assert recipe.migration_metadata == {}


def test_accepts_legacy_migration_metadata():
    recipe = Recipe(
        name="Farine",
        legacy_id=42,
        status=RecipeStatus.archived,
        quality_status=RecipeQualityStatus.text_only,
        migration_metadata={"source_table": "mkg_recipe", "imported": True},
    )
    assert recipe.legacy_id == 42
    assert recipe.status == RecipeStatus.archived
    assert recipe.quality_status == RecipeQualityStatus.text_only
    assert recipe.migration_metadata["source_table"] == "mkg_recipe"


def test_accepts_acyclic_structured_preparation_constraints():
    recipe = Recipe(
        name="Bœuf bourguignon",
        steps=[
            Step(
                name="Mariner",
                rank=1,
                timing_constraints=[{
                    "key": "marinade",
                    "label": "Mettre le bœuf à mariner",
                    "kind": "marinating",
                    "duration_type": "passive",
                    "duration_minutes": 24 * 60,
                    "reminder_lead_minutes": 4 * 60,
                }],
            ),
            Step(
                name="Cuire",
                rank=2,
                timing_constraints=[{
                    "key": "cuisson",
                    "label": "Lancer la cuisson",
                    "kind": "cooking",
                    "duration_type": "passive",
                    "duration_minutes": 4 * 60,
                    "depends_on": ["marinade"],
                }],
            ),
        ],
    )

    assert recipe.steps[1].timing_constraints[0].depends_on == ["marinade"]


@pytest.mark.parametrize(
    "steps, message",
    [
        (
            [
                Step(
                    name="A",
                    rank=1,
                    timing_constraints=[{
                        "key": "same",
                        "label": "A",
                        "kind": "active",
                        "duration_type": "active",
                        "duration_minutes": 5,
                    }],
                ),
                Step(
                    name="B",
                    rank=2,
                    timing_constraints=[{
                        "key": "same",
                        "label": "B",
                        "kind": "waiting",
                        "duration_type": "passive",
                        "duration_minutes": 5,
                    }],
                ),
            ],
            "keys must be unique",
        ),
        (
            [Step(
                name="A",
                rank=1,
                timing_constraints=[{
                    "key": "a",
                    "label": "A",
                    "kind": "active",
                    "duration_type": "active",
                    "duration_minutes": 5,
                    "depends_on": ["missing"],
                }],
            )],
            "unknown dependencies",
        ),
        (
            [
                Step(
                    name="A",
                    rank=1,
                    timing_constraints=[{
                        "key": "a",
                        "label": "A",
                        "kind": "active",
                        "duration_type": "active",
                        "duration_minutes": 5,
                        "depends_on": ["b"],
                    }],
                ),
                Step(
                    name="B",
                    rank=2,
                    timing_constraints=[{
                        "key": "b",
                        "label": "B",
                        "kind": "waiting",
                        "duration_type": "passive",
                        "duration_minutes": 5,
                        "depends_on": ["a"],
                    }],
                ),
            ],
            "acyclic graph",
        ),
    ],
)
def test_rejects_invalid_preparation_constraint_graph(steps, message):
    with pytest.raises(ValueError, match=message):
        Recipe(name="Invalide", steps=steps)
