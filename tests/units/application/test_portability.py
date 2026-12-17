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

    async def find_all(self) -> list[PortableItem]:
        return list(self.items.values())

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
