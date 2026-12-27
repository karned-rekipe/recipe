from __future__ import annotations

from collections.abc import AsyncIterator
from hashlib import sha256
from uuid import UUID

from pydantic import BaseModel
import pytest

from application.portability import (
    EntityBinding,
    PortabilityValidationError,
    RecipePortabilityService,
)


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
