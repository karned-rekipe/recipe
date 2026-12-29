from __future__ import annotations

from collections.abc import AsyncIterator
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from uuid import UUID

from pydantic import BaseModel
import pytest

from application.portability import (
    EntityBinding,
    PortabilityValidationError,
    RecipePortabilityService,
)
from adapters.output.memory.repositories.recipe_repository import InMemoryRecipeRepository
from application.services.recipe_service import RecipeService
from domain.models.ingredient import Ingredient
from domain.models.recipe import Recipe
from domain.models.recipe_component import RecipeComponent
from domain.models.recipe_ingredient import RecipeIngredient
from uuid6 import uuid7


class PortableItem(BaseModel):
    uuid: UUID
    name: str
    version: int = 1


class FakeService:
    def __init__(self) -> None:
        self.items: dict[UUID, PortableItem] = {}
        self.streamed = 0

    async def find_all(self) -> list[PortableItem]:
        return list(self.items.values())

    async def stream_portability(self) -> AsyncIterator[PortableItem]:
        for item in self.items.values():
            self.streamed += 1
            yield item

    async def count_portability(self) -> int:
        return len(self.items)

    async def read(self, uuid: UUID) -> PortableItem | None:
        return self.items.get(uuid)

    async def create(self, entity: PortableItem) -> PortableItem:
        self.items[entity.uuid] = entity
        return entity

    async def update(self, entity: PortableItem) -> PortableItem:
        self.items[entity.uuid] = entity
        return entity


async def _lines(content: bytes) -> AsyncIterator[bytes]:
    for line in content.splitlines(keepends=True):
        yield line


@pytest.mark.parametrize("mode", ["validate", "apply"])
async def test_temporary_index_is_removed_on_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    target = FakeService()
    service = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    item = PortableItem(uuid=UUID(int=101), name="test")
    content = (b'{"type":"item","schema_version":"1.0","data":'
               + item.model_dump_json().encode() + b"}\n")

    async def interrupted() -> AsyncIterator[bytes]:
        yield content
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        if mode == "validate":
            await service.validate(interrupted(), expected_sha256=sha256(content).hexdigest())
        else:
            await service.apply(interrupted(), expected_sha256=sha256(content).hexdigest(), strategy="merge")
    assert not list(tmp_path.iterdir())
    assert target.items == {}


async def test_validation_detects_duplicate_at_end_of_large_stream() -> None:
    target = FakeService()
    service = RecipePortabilityService((EntityBinding("item", PortableItem, target),))

    def line(number: int) -> bytes:
        item = PortableItem(uuid=UUID(int=number + 1), name="test")
        return (b'{"type":"item","schema_version":"1.0","data":'
                + item.model_dump_json().encode() + b"}\n")

    async def stream() -> AsyncIterator[bytes]:
        for number in range(10_000):
            yield line(number)
        yield line(0)

    with pytest.raises(PortabilityValidationError) as error:
        await service.validate(stream(), expected_sha256="0" * 64)
    assert error.value.code == "duplicate_uuid"
    assert target.items == {}


@pytest.mark.parametrize("existing", [False, True])
async def test_import_rejects_an_unpersisted_change(existing: bool) -> None:
    class SilentFailureService(FakeService):
        async def create(self, entity: PortableItem) -> PortableItem:
            return entity

        async def update(self, entity: PortableItem) -> PortableItem:
            return entity

    source = FakeService()
    target = SilentFailureService()
    item = PortableItem(uuid=UUID(int=86), name="imported")
    source.items[item.uuid] = item
    if existing:
        target.items[item.uuid] = item.model_copy(update={"name": "old"})
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])

    with pytest.raises(PortabilityValidationError) as error:
        await importer.apply(_lines(content), expected_sha256=sha256(content).hexdigest(),
                             strategy="merge")

    assert error.value.code == "persisted_mismatch"


async def test_export_streams_without_loading_all() -> None:
    source = FakeService()
    for number in range(250):
        item = PortableItem(uuid=UUID(int=number + 1), name=f"item-{number}")
        source.items[item.uuid] = item
    exporter = RecipePortabilityService((EntityBinding(
        "item", PortableItem, source, source.stream_portability, source.count_portability
    ),))

    assert await exporter.object_count() == 250
    stream = exporter.export_lines()
    first = await anext(stream)
    assert b'"name":"item-0"' in first
    assert source.streamed == 1
    remaining = [line async for line in stream]
    assert len(remaining) == 249
    assert source.streamed == 250


async def test_export_fails_if_object_count_changes() -> None:
    source = FakeService()
    for number in range(101):
        item = PortableItem(uuid=UUID(int=number + 1), name=f"item-{number}")
        source.items[item.uuid] = item
    exporter = RecipePortabilityService((EntityBinding(
        "item", PortableItem, source, source.stream_portability, source.count_portability
    ),))
    stream = exporter.export_lines(expected_count=102)
    with pytest.raises(PortabilityValidationError, match="changé"):
        _ = [line async for line in stream]


async def test_export_dry_run_apply_and_replay_are_tenant_safe() -> None:
    source = FakeService()
    target = FakeService()
    item = PortableItem(
        uuid=UUID("019b2e68-0000-7000-8000-000000000086"),
        name="portable",
    )
    source.items[item.uuid] = item
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])
    digest = sha256(content).hexdigest()

    dry_run = await importer.validate(_lines(content), expected_sha256=digest)
    applied = await importer.apply(
        _lines(content),
        expected_sha256=digest,
        strategy="merge",
    )
    replay = await importer.apply(
        _lines(content),
        expected_sha256=digest,
        strategy="merge",
    )

    assert dry_run["writes_performed"] is False
    assert target.items[item.uuid] == item
    assert applied["created"] == 1
    assert replay["unchanged"] == 1
    assert replay["idempotent"] is True


@pytest.mark.parametrize("use_file", [False, True])
async def test_empty_tenant_import_resumes_an_identical_subset_without_duplicates(
    tmp_path: Path, use_file: bool,
) -> None:
    source, target = FakeService(), FakeService()
    first = PortableItem(uuid=UUID(int=101), name="premier")
    second = PortableItem(uuid=UUID(int=102), name="second")
    source.items.update({first.uuid: first, second.uuid: second})
    target.items[first.uuid] = first
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])
    digest = sha256(content).hexdigest()

    source_path = tmp_path / "source.ndjson"
    source_path.write_bytes(content)
    async def apply():
        return await importer.apply(None if use_file else _lines(content),
                                    source_path=source_path if use_file else None,
                                    expected_sha256=digest, strategy="replace_empty_tenant")
    resumed = await apply()
    assert resumed["created"] == 1 and resumed["unchanged"] == 1 and resumed["verified"] is True
    assert target.items == source.items
    replay = await apply()
    assert replay["created"] == 0 and replay["unchanged"] == 2


@pytest.mark.parametrize("foreign", [False, True])
async def test_empty_tenant_import_refuses_conflicts_before_writes(foreign: bool) -> None:
    source, target = FakeService(), FakeService()
    first = PortableItem(uuid=UUID(int=101), name="premier")
    second = PortableItem(uuid=UUID(int=102), name="second")
    source.items.update({first.uuid: first, second.uuid: second})
    existing = PortableItem(uuid=UUID(int=103) if foreign else first.uuid, name="autre")
    target.items[existing.uuid] = existing
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])
    before = dict(target.items)
    with pytest.raises(PortabilityValidationError) as error:
        await importer.apply(_lines(content), expected_sha256=sha256(content).hexdigest(),
                             strategy="replace_empty_tenant")
    assert error.value.code == "tenant_not_empty"
    assert target.items == before


async def test_validation_rejects_bad_checksum_without_writes() -> None:
    target = FakeService()
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = (
        b'{"type":"item","schema_version":"1.0","data":'
        b'{"uuid":"019b2e68-0000-7000-8000-000000000086",'
        b'"name":"portable","version":1}}\n'
    )

    with pytest.raises(PortabilityValidationError, match="Checksum"):
        await importer.validate(_lines(content), expected_sha256="0" * 64)
    assert target.items == {}


async def test_dry_run_counts_creations_updates_and_unchanged_without_writes() -> None:
    source, target = FakeService(), FakeService()
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    created = PortableItem(uuid=UUID(int=101), name="new")
    updated = PortableItem(uuid=UUID(int=102), name="updated")
    unchanged = PortableItem(uuid=UUID(int=103), name="same")
    source.items.update({item.uuid: item for item in (created, updated, unchanged)})
    target.items[updated.uuid] = updated.model_copy(update={"name": "old"})
    target.items[unchanged.uuid] = unchanged
    before = dict(target.items)
    content = b"".join([line async for line in exporter.export_lines()])
    digest = sha256(content).hexdigest()

    report = await importer.validate(_lines(content), expected_sha256=digest)
    assert report["planned"] == {"create": 1, "update": 1, "unchanged": 1}
    assert target.items == before
    target.items[updated.uuid] = target.items[updated.uuid].model_copy(update={"version": 2})
    changed = await importer.validate(_lines(content), expected_sha256=digest)
    assert changed["planned"] == report["planned"]
    assert changed["target_state_sha256"] != report["target_state_sha256"]
    target.items[updated.uuid] = before[updated.uuid]
    result = await importer.apply(_lines(content), expected_sha256=digest, strategy="merge")
    assert (result["created"], result["updated"], result["unchanged"]) == (1, 1, 1)
    replay = await importer.validate(_lines(content), expected_sha256=digest)
    assert replay["planned"] == {"create": 0, "update": 0, "unchanged": 3}


def _portable_line(kind: str, entity: BaseModel) -> bytes:
    return (json.dumps({"type": kind, "schema_version": "1.0",
                        "data": entity.model_dump(mode="json")}) + "\n").encode()


async def test_parent_recipe_imports_after_child_and_catalog_even_when_file_is_reversed() -> None:
    ingredient_store, recipe_store = FakeService(), FakeService()
    ingredient = Ingredient(uuid=uuid7(), name="Farine")
    child = Recipe(uuid=uuid7(), name="Base", ingredients=[
        RecipeIngredient(ingredient_uuid=ingredient.uuid, quantity=1, unit="g")])
    parent = Recipe(uuid=uuid7(), name="Gâteau", components=[
        RecipeComponent(recipe_uuid=child.uuid, label="Base", rank=1)])
    content = (_portable_line("recipe", parent) + _portable_line("recipe", child)
               + _portable_line("ingredient", ingredient))

    class CheckedRecipes(FakeService):
        async def create(self, entity):
            assert all(child.recipe_uuid in self.items for child in entity.components)
            assert all(line.ingredient_uuid in ingredient_store.items for line in entity.ingredients)
            return await super().create(entity)

    recipe_store = CheckedRecipes()
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, ingredient_store),
                                         EntityBinding("recipe", Recipe, recipe_store)))
    digest = sha256(content).hexdigest()
    preview = await service.validate(_lines(content), expected_sha256=digest)
    assert preview["writes_performed"] is False
    result = await service.apply(_lines(content), expected_sha256=digest, strategy="merge")
    assert result["created"] == 3 and result["verified"] is True
    assert list(recipe_store.items) == [child.uuid, parent.uuid]
    replay = await service.apply(_lines(content), expected_sha256=digest, strategy="merge")
    assert replay["unchanged"] == 3


async def test_missing_recipe_reference_and_cycles_fail_without_writes() -> None:
    recipe_store, ingredient_store = FakeService(), FakeService()
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, ingredient_store),
                                         EntityBinding("recipe", Recipe, recipe_store)))
    child_id, parent_id, missing_id = uuid7(), uuid7(), uuid7()
    parent = Recipe(uuid=parent_id, name="Parent", ingredients=[
        RecipeIngredient(ingredient_uuid=missing_id, quantity=1, unit="g")])
    missing = _portable_line("recipe", parent)
    for action in ("validate", "apply"):
        with pytest.raises(PortabilityValidationError) as error:
            kwargs = {"strategy": "merge"} if action == "apply" else {}
            await getattr(service, action)(_lines(missing), expected_sha256=sha256(missing).hexdigest(), **kwargs)
        assert error.value.code == "reference_missing"
    assert not recipe_store.items and not ingredient_store.items

    parent = Recipe(uuid=parent_id, name="Parent", components=[
        RecipeComponent(recipe_uuid=child_id, label="Enfant", rank=1)])
    child = Recipe(uuid=child_id, name="Enfant", components=[
        RecipeComponent(recipe_uuid=parent_id, label="Parent", rank=1)])
    cycle = _portable_line("recipe", parent) + _portable_line("recipe", child)
    with pytest.raises(PortabilityValidationError) as error:
        await service.validate(_lines(cycle), expected_sha256=sha256(cycle).hexdigest())
    assert error.value.code == "recipe_reference_cycle"
    assert not recipe_store.items


async def test_recipe_reference_may_already_exist_in_the_target() -> None:
    recipe_store, ingredient_store = FakeService(), FakeService()
    ingredient = Ingredient(uuid=uuid7(), name="Farine")
    ingredient_store.items[ingredient.uuid] = ingredient
    recipe = Recipe(uuid=uuid7(), name="Base", ingredients=[
        RecipeIngredient(ingredient_uuid=ingredient.uuid, quantity=1, unit="g")])
    content = _portable_line("recipe", recipe)
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, ingredient_store),
                                         EntityBinding("recipe", Recipe, recipe_store)))
    result = await service.apply(_lines(content), expected_sha256=sha256(content).hexdigest(),
                                 strategy="merge")
    assert result["verified"] is True and result["created"] == 1


async def test_file_backed_import_checks_the_replayed_file_before_writes(tmp_path: Path) -> None:
    target = FakeService()
    service = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    item = PortableItem(uuid=UUID(int=86), name="portable")
    content = _portable_line("item", item)
    path = tmp_path / "portable.ndjson"
    path.write_bytes(content)
    with pytest.raises(PortabilityValidationError) as error:
        await service.apply(None, source_path=path, expected_sha256="0" * 64, strategy="merge")
    assert error.value.code == "content_checksum_invalid" and not target.items
    result = await service.apply(None, source_path=path,
                                 expected_sha256=sha256(content).hexdigest(), strategy="merge")
    assert result["created"] == 1 and target.items[item.uuid] == item


async def test_parent_and_child_replay_with_real_recipe_service(logger) -> None:
    source = RecipeService(InMemoryRecipeRepository(), logger)
    target = RecipeService(InMemoryRecipeRepository(), logger)
    ingredient_store = FakeService()
    ingredient = Ingredient(uuid=uuid7(), name="Farine")
    child = await source.create(Recipe(name="Base", ingredients=[
        RecipeIngredient(ingredient_uuid=ingredient.uuid, quantity=1, unit="g")]))
    parent = await source.create(Recipe(name="Gâteau", components=[
        RecipeComponent(recipe_uuid=child.uuid, label="Base", rank=1)]))
    content = (_portable_line("recipe", parent) + _portable_line("recipe", child)
               + _portable_line("ingredient", ingredient))
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, ingredient_store),
                                         EntityBinding("recipe", Recipe, target)))
    result = await service.apply(_lines(content), expected_sha256=sha256(content).hexdigest(),
                                 strategy="merge")
    restored = await target.read(parent.uuid)
    assert result["created"] == 3 and result["verified"] is True
    assert restored is not None and restored.components[0].recipe_uuid == child.uuid
    assert restored.ingredients[0].ingredient_uuid == ingredient.uuid


@pytest.mark.parametrize("state,ready", [("empty", True), ("partial", True), ("foreign", False), ("changed", False)])
async def test_empty_import_preview_detects_existing_target_data(state: str, ready: bool) -> None:
    source, target = FakeService(), FakeService()
    first = PortableItem(uuid=UUID(int=101), name="premier")
    second = PortableItem(uuid=UUID(int=102), name="second")
    source.items.update({first.uuid: first, second.uuid: second})
    if state == "partial":
        target.items[first.uuid] = first
    elif state == "foreign":
        foreign = PortableItem(uuid=UUID(int=103), name="autre")
        target.items[foreign.uuid] = foreign
    elif state == "changed":
        target.items[first.uuid] = first.model_copy(update={"name": "modifié"})
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])
    original = dict(target.items)

    report = await importer.validate(_lines(content), expected_sha256=sha256(content).hexdigest())

    assert report["empty_import_ready"] is ready
    assert report["target_counts"] == {"item": len(original)}
    assert target.items == original


async def test_ingredient_substitution_references_are_validated_before_import() -> None:
    source_id, substitute_id = uuid7(), uuid7()
    ingredient = Ingredient(uuid=source_id, name="Farine", substitution_profile={
        "substitute_ingredient_uuids": [substitute_id],
    })
    substitute = Ingredient(uuid=substitute_id, name="Alternative", substitution_profile={
        "substitute_ingredient_uuids": [source_id],
    })
    store = FakeService()
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, store),))
    missing = _portable_line("ingredient", ingredient)
    for action in ("validate", "apply"):
        with pytest.raises(PortabilityValidationError) as error:
            kwargs = {"strategy": "merge"} if action == "apply" else {}
            await getattr(service, action)(_lines(missing), expected_sha256=sha256(missing).hexdigest(), **kwargs)
        assert error.value.code == "reference_missing"
    assert not store.items

    content = missing + _portable_line("ingredient", substitute)
    digest = sha256(content).hexdigest()
    assert (await service.validate(_lines(content), expected_sha256=digest))["writes_performed"] is False
    result = await service.apply(_lines(content), expected_sha256=digest, strategy="replace_empty_tenant")
    assert result["created"] == 2 and result["verified"] is True
    assert store.items[ingredient.uuid].substitution_profile.substitute_ingredient_uuids == [substitute.uuid]
    replay = await service.apply(_lines(content), expected_sha256=digest, strategy="replace_empty_tenant")
    assert replay["unchanged"] == 2


async def test_ingredient_substitution_can_resolve_in_the_target() -> None:
    source_id, substitute_id = uuid7(), uuid7()
    ingredient = Ingredient(uuid=source_id, name="Farine", substitution_profile={
        "substitute_ingredient_uuids": [substitute_id],
    })
    substitute = Ingredient(uuid=substitute_id, name="Alternative")
    store = FakeService()
    store.items[substitute.uuid] = substitute
    service = RecipePortabilityService((EntityBinding("ingredient", Ingredient, store),))
    content = _portable_line("ingredient", ingredient)
    digest = sha256(content).hexdigest()
    assert (await service.validate(_lines(content), expected_sha256=digest))["writes_performed"] is False
    result = await service.apply(_lines(content), expected_sha256=digest, strategy="merge")
    assert result["created"] == 1 and result["verified"] is True
    assert store.items[substitute.uuid] == substitute


@pytest.mark.parametrize("count", [0, 100, 101, 250])
async def test_collision_report_is_bounded_and_complete(count: int) -> None:
    source, target = FakeService(), FakeService()
    for number in range(count):
        item = PortableItem(uuid=UUID(int=number + 1), name=f"new-{number}")
        source.items[item.uuid] = item
        target.items[item.uuid] = item.model_copy(update={"name": f"old-{number}"})
    exporter = RecipePortabilityService((EntityBinding("item", PortableItem, source),))
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))
    content = b"".join([line async for line in exporter.export_lines()])
    before = dict(target.items)
    report = await importer.validate(_lines(content), expected_sha256=sha256(content).hexdigest())
    assert report["collision_count"] == report["planned"]["update"] == count
    assert len(report["collisions"]) == min(count, 100)
    assert report["collisions_truncated"] is (count > 100)
    assert bool(report["warnings"]) is (count > 100)
    assert target.items == before
    if count > 100:
        last = UUID(int=count)
        target.items[last] = target.items[last].model_copy(update={"version": 2})
        changed = await importer.validate(_lines(content), expected_sha256=sha256(content).hexdigest())
        assert changed["target_state_sha256"] != report["target_state_sha256"]


async def test_ten_thousand_collisions_do_not_accumulate_in_python_memory() -> None:
    import tracemalloc
    target = FakeService()
    count = 10_000
    for number in range(count):
        item = PortableItem(uuid=UUID(int=number + 1), name="old")
        target.items[item.uuid] = item
    importer = RecipePortabilityService((EntityBinding("item", PortableItem, target),))

    def line(number: int) -> bytes:
        item = PortableItem(uuid=UUID(int=number + 1), name="new")
        return (b'{"type":"item","schema_version":"1.0","data":'
                + item.model_dump_json().encode() + b"}\n")

    digest = sha256()
    for number in range(count):
        digest.update(line(number))

    async def stream() -> AsyncIterator[bytes]:
        for number in range(count):
            yield line(number)

    tracemalloc.start()
    try:
        report = await importer.validate(stream(), expected_sha256=digest.hexdigest())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert report["collision_count"] == count and len(report["collisions"]) == 100
    assert report["collisions_truncated"] is True
    assert peak < 8 * 1024 * 1024
