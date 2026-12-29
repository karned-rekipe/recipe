from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

from application.portability_references import PortabilityReferences


def test_dependency_order_is_stable_and_ignores_external_nodes() -> None:
    def recipe(number: int, children: list[int]) -> SimpleNamespace:
        return SimpleNamespace(
            uuid=UUID(int=number), ingredients=[], equipment=[], tag_uuids=[],
            components=[SimpleNamespace(recipe_uuid=UUID(int=child)) for child in children],
        )

    with PortabilityReferences() as refs:
        for recipe_id, children in ((5, [1, 3]), (4, [2]), (3, [99]), (1, [2]), (2, [])):
            assert refs.observe("recipe", recipe(recipe_id, children), recipe_id)
        assert refs.prepare_recipe_order()
        assert list(refs.positions("recipe", recipe_order=True)) == [2, 1, 3, 4, 5]
        assert list(refs.positions("recipe")) == [5, 4, 3, 1, 2]
        assert refs.prepare_recipe_order()


def test_dependency_cycle_is_detected_before_import() -> None:
    def recipe(number: int, child: int) -> SimpleNamespace:
        return SimpleNamespace(uuid=UUID(int=number), ingredients=[], equipment=[], tag_uuids=[],
                               components=[SimpleNamespace(recipe_uuid=UUID(int=child))])

    with PortabilityReferences() as refs:
        refs.observe("recipe", recipe(1, 2))
        refs.observe("recipe", recipe(2, 1))
        assert not refs.prepare_recipe_order()
        assert not refs.prepare_recipe_order()
