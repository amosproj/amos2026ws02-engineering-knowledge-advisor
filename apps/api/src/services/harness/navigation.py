from collections.abc import Sequence

from services import KnowledgeLookup, MachineLookup, RecordNavigator
from services.ograg.ontology import ClassName, Ontology, PropertyName
from services.records import Record, RecordStore


class DefaultRecordNavigator(RecordNavigator):
    def __init__(self, store: RecordStore, ontology: Ontology) -> None:
        self._store = store
        self._ontology = ontology
        self._knowledge_link_names: tuple[str, ...] = tuple(
            sorted(ontology.get_parent_link_names(ClassName.KNOWLEDGE_ITEM))
        )

    async def get_knowledge(self, record_ids: Sequence[str]) -> KnowledgeLookup:
        found_ids: set[str] = {
            record.id for record in await self._store.get_records(record_ids)
        }
        linking: list[Record] = await self._store.get_linking_records(
            sorted(found_ids), property_names=self._knowledge_link_names
        )
        return KnowledgeLookup(
            knowledge={
                record_id: [
                    record
                    for record in linking
                    if record.cls == ClassName.KNOWLEDGE_ITEM
                    and _links_to(record, record_id, self._knowledge_link_names)
                ]
                for record_id in record_ids
                if record_id in found_ids
            },
            not_found=[
                record_id for record_id in record_ids if record_id not in found_ids
            ],
        )

    async def get_machines(self, record_ids: Sequence[str]) -> MachineLookup:
        machines_by_origin: dict[str, list[Record]] = await self._find_machines(
            record_ids
        )
        machines: list[Record] = list(
            {
                machine.id: machine
                for record_id in record_ids
                for machine in machines_by_origin.get(record_id, [])
            }.values()
        )
        return MachineLookup(
            machines=machines,
            record_ids={
                machine.id: [
                    record_id
                    for record_id in record_ids
                    if any(
                        found.id == machine.id
                        for found in machines_by_origin.get(record_id, [])
                    )
                ]
                for machine in machines
            },
            root_assembly_group_ids=await self._find_root_assembly_group_ids(
                [machine.id for machine in machines]
            ),
            not_found=[
                record_id
                for record_id in record_ids
                if not machines_by_origin.get(record_id)
            ],
        )

    async def _find_machines(
        self, record_ids: Sequence[str]
    ) -> dict[str, list[Record]]:
        frontier: dict[str, list[Record]] = {
            record.id: [record] for record in await self._store.get_records(record_ids)
        }
        visited: dict[str, set[str]] = {origin: {origin} for origin in frontier}
        found: dict[str, list[Record]] = {}
        while frontier:
            parent_ids_by_origin: dict[str, list[str]] = {}
            for origin, records in frontier.items():
                found.setdefault(origin, []).extend(
                    record for record in records if record.cls == ClassName.MACHINE
                )
                parent_ids: list[str] = [
                    parent_id
                    for record in records
                    for parent_id in self._get_parent_ids(record)
                    if parent_id not in visited[origin]
                ]
                visited[origin].update(parent_ids)
                if parent_ids:
                    parent_ids_by_origin[origin] = list(dict.fromkeys(parent_ids))
            parents_by_id: dict[str, Record] = {
                record.id: record
                for record in await self._store.get_records(
                    sorted(
                        {
                            parent_id
                            for parent_ids in parent_ids_by_origin.values()
                            for parent_id in parent_ids
                        }
                    )
                )
            }
            frontier = {
                origin: [
                    parents_by_id[parent_id]
                    for parent_id in parent_ids
                    if parent_id in parents_by_id
                ]
                for origin, parent_ids in parent_ids_by_origin.items()
            }
        return found

    async def _find_root_assembly_group_ids(
        self, machine_ids: Sequence[str]
    ) -> dict[str, str]:
        if not machine_ids:
            return {}
        roots: list[Record] = await self._store.get_linking_records(
            machine_ids, property_names=(PropertyName.ROOT_OF,)
        )
        found: dict[str, str] = {}
        for root in roots:
            group_ids: list[str] = [
                link.target_id
                for link in root.links
                if link.property_name == PropertyName.INSTANCE_OF
            ]
            for link in root.links:
                if link.property_name == PropertyName.ROOT_OF and group_ids:
                    found.setdefault(link.target_id, group_ids[0])
        return found

    def _get_parent_ids(self, record: Record) -> list[str]:
        parent_link_names: set[str] = self._ontology.get_parent_link_names(record.cls)
        return [
            link.target_id
            for link in record.links
            if link.property_name in parent_link_names
        ]


def _links_to(record: Record, target_id: str, property_names: Sequence[str]) -> bool:
    return any(
        link.target_id == target_id and link.property_name in property_names
        for link in record.links
    )
