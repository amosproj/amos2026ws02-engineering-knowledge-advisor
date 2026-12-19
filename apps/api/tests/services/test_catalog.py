from dataclasses import replace
from typing import Any

import pytest
from fakes import build_ontology_with, load_ontology, make_catalog, make_service
from sqlalchemy.ext.asyncio import AsyncSession

import services.catalog.service as catalog_service_module
from services import JsonValue, Link, Record, RecordError
from services.cad.model import BoundingBox, CadDefinition, CadModel, CadOccurrence
from services.catalog import CatalogService, TreeNode
from services.catalog.records import (
    NotFoundError,
    create_record,
    delete_tree,
    get_children,
    get_record,
    get_tree_to_delete,
    update_record,
)
from services.catalog.service import get_files_status
from services.ograg.ontology import Ontology, Property
from services.ograg.service import DeleteResult, OgRagService, ParentLimitError
from services.uploads import UploadStatus

pytestmark = pytest.mark.anyio

# the in-memory store ignores transactions
TX = AsyncSession()
ITEM_ID: str = "KI-1"
# a second parent link of CAD files: to an assembly group
PART_OF_GROUP: dict[str, Any] = {
    "@id": "og:partOfGroup",
    "@type": "rdf:Property",
    "domain": "og:CadFile",
    "range": "og:AssemblyGroup",
    "og:edgeType": "parent",
}


async def create_tree(ograg: OgRagService) -> tuple[str, str, str]:
    machine_id, _ = await create_record(
        ograg, TX, {"@type": "Machine", "name": "Robot cell", "identifier": "RC-01"}
    )
    group_id, _ = await create_record(
        ograg,
        TX,
        {
            "@type": "AssemblyGroup",
            "name": "Input tray",
            "identifier": "AG-01",
            "definedIn": machine_id,
        },
    )
    cad_file_id, _ = await create_record(
        ograg,
        TX,
        {
            "@type": "CadFile",
            "format": "STEP",
            "name": "cell.step",
            "partOf": machine_id,
        },
    )
    return machine_id, group_id, cad_file_id


async def add_instance(
    ograg: OgRagService, name: str, group_id: str, **links: JsonValue
) -> str:
    instance_id, _ = await create_record(
        ograg,
        TX,
        {"@type": "AssemblyInstance", "name": name, "instanceOf": group_id, **links},
    )
    return instance_id


async def add_item(ograg: OgRagService, group_id: str) -> None:
    await ograg.upsert_record(
        ITEM_ID,
        {
            "@type": "KnowledgeItem",
            "statement": "Chamfer the nest.",
            "appliesTo": [group_id],
        },
    )


async def test_children_are_the_records_whose_parent_links_point_to_the_parent():
    ograg: OgRagService = make_service()
    machine_id, group_id, cad_file_id = await create_tree(ograg)
    await add_item(ograg, group_id)

    machine_children: list[Record] = await get_children(ograg, TX, [machine_id])
    assert sorted(rec.id for rec in machine_children) == sorted([group_id, cad_file_id])
    group_children: list[Record] = await get_children(ograg, TX, [group_id])
    assert [rec.id for rec in group_children] == [ITEM_ID]
    dependents: list[Record] = await get_children(
        ograg, TX, [group_id], dependents_only=True
    )
    assert dependents == []


async def test_a_record_of_another_class_is_not_found():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)
    assert (await get_record(ograg, TX, group_id)).cls == "AssemblyGroup"
    with pytest.raises(NotFoundError):
        await get_record(ograg, TX, machine_id, "AssemblyGroup")
    with pytest.raises(NotFoundError):
        await get_record(ograg, TX, "missing")


async def test_a_child_needs_an_existing_parent_of_the_right_class():
    ograg: OgRagService = make_service()
    _, group_id, _ = await create_tree(ograg)
    with pytest.raises(RecordError):
        await create_record(
            ograg,
            TX,
            {
                "@type": "AssemblyGroup",
                "identifier": "x",
                "name": "x",
                "definedIn": group_id,
            },
        )
    with pytest.raises(RecordError):
        await create_record(
            ograg,
            TX,
            {
                "@type": "CadFile",
                "format": "STEP",
                "name": "x.step",
                "partOf": group_id,
            },
        )
    with pytest.raises(RecordError):
        await create_record(
            ograg,
            TX,
            {
                "@type": "CadFile",
                "format": "STEP",
                "name": "x.step",
                "partOf": "missing",
            },
        )


async def test_an_update_changes_only_the_given_fields():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)

    await update_record(ograg, TX, group_id, {"name": " Tray "})

    group: Record = await get_record(ograg, TX, group_id)
    assert group.graph["name"] == "Tray"
    assert group.graph["identifier"] == "AG-01"
    assert group.graph["definedIn"] == machine_id


async def test_invalid_fields_are_refused():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)
    with pytest.raises(RecordError):
        await create_record(ograg, TX, {"@type": "Machine", "name": "  "})
    with pytest.raises(RecordError):
        await update_record(ograg, TX, machine_id, {"name": None})
    with pytest.raises(RecordError):
        await update_record(ograg, TX, group_id, {"colour": "red"})
    # a link must still name a record of the right class
    with pytest.raises(RecordError):
        await update_record(ograg, TX, group_id, {"definedIn": group_id})
    with pytest.raises(NotFoundError):
        await update_record(ograg, TX, "missing", {"name": "x"})


async def test_an_update_is_a_json_merge_patch():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    other_id: str = await add_instance(ograg, "Feeder:1", group_id, partOf=root_id)
    inner_id: str = await add_instance(ograg, "Gripper:1", group_id, partOf=root_id)
    await update_record(
        ograg, TX, group_id, {"properties": {"sizeX": 0.8, "sizeY": 0.5}}
    )

    # nested objects merge key by key, null removes a key
    await update_record(
        ograg, TX, group_id, {"properties": {"sizeX": 0.9, "sizeY": None}}
    )
    group: Record = await get_record(ograg, TX, group_id)
    assert group.graph["properties"] == {"@type": "AssemblyProperties", "sizeX": 0.9}
    # links are replaced as a whole
    await update_record(ograg, TX, inner_id, {"instanceOf": None, "partOf": other_id})
    moved: Record = await get_record(ograg, TX, inner_id)
    assert (moved.graph.get("instanceOf"), moved.graph["partOf"]) == (None, other_id)


async def test_identifiers_may_be_shared():
    ograg: OgRagService = make_service()
    machine_id, _, _ = await create_tree(ograg)

    other_id, _ = await create_record(
        ograg, TX, {"@type": "Machine", "name": "Other", "identifier": "RC-01"}
    )

    assert await ograg.store.find_record_ids("Machine", "rc-01", TX) == sorted(
        [machine_id, other_id]
    )


async def test_deleting_a_machine_deletes_its_tree_and_keeps_knowledge():
    ograg: OgRagService = make_service()
    machine_id, group_id, cad_file_id = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    await add_item(ograg, group_id)

    tree: list[Record] = await get_tree_to_delete(ograg, TX, machine_id)
    assert tree[0].id == machine_id
    assert sorted(rec.id for rec in tree[1:]) == sorted(
        [group_id, root_id, cad_file_id]
    )
    result: DeleteResult = await delete_tree(ograg, TX, tree)

    assert result.deleted_ids == [rec.id for rec in reversed(tree)]
    assert result.marked_ids == [ITEM_ID]
    item: Record | None = await ograg.store.get_record(ITEM_ID)
    assert item is not None and item.review


async def test_deleting_an_instance_deletes_the_instances_inside_it_first():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    inner_id: str = await add_instance(ograg, "Gripper:1", group_id, partOf=root_id)
    innermost_id: str = await add_instance(ograg, "Finger:1", group_id, partOf=inner_id)

    # the group they are instances of stays
    tree: list[Record] = await get_tree_to_delete(ograg, TX, root_id)
    assert [rec.id for rec in tree] == [root_id, inner_id, innermost_id]
    result: DeleteResult = await delete_tree(ograg, TX, tree)
    assert result.deleted_ids == [innermost_id, inner_id, root_id]
    assert (await get_record(ograg, TX, group_id)).id == group_id


async def test_records_written_by_the_generic_endpoint_are_handled():
    ograg: OgRagService = make_service()
    await ograg.upsert_record(
        "M-raw",
        {"@type": "Machine", "og:name": "Raw", "og:identifier": " RC-02 "},
    )

    await update_record(ograg, TX, "M-raw", {"identifier": None})
    raw: Record = await get_record(ograg, TX, "M-raw")
    assert raw.graph["name"] == "Raw"
    assert "identifier" not in raw.graph


def test_the_files_status_is_the_most_urgent_upload_status():
    assert get_files_status([]) is None
    ready, failed = UploadStatus.READY, UploadStatus.FAILED
    assert get_files_status([ready, ready]) == ready
    assert get_files_status([ready, failed]) == failed
    assert get_files_status([failed, UploadStatus.PROCESSING, ready]) == "processing"
    assert get_files_status([UploadStatus.PROCESSING, UploadStatus.UPLOADING]) == (
        "uploading"
    )
    assert get_files_status([UploadStatus.QUEUED, UploadStatus.FAILED]) == "queued"


async def test_a_status_counts_only_the_file_records_pointing_straight_at_the_record():
    onto: Ontology = build_ontology_with(PART_OF_GROUP)
    part_of: Property = replace(onto.properties["CadFile", "partOf"], required=False)
    ograg: OgRagService = make_service(onto.copy_with_changes(add=[part_of]))
    machine_id, group_id, _ = await create_tree(ograg)
    group_file_id, _ = await create_record(
        ograg,
        TX,
        {
            "@type": "CadFile",
            "format": "STEP",
            "name": "tray.step",
            "partOfGroup": group_id,
        },
    )
    catalog: CatalogService = make_catalog(ograg)
    await catalog.uploads.start_upload(group_file_id, "files/tray", 300, TX)

    assert await catalog.get_status(TX, group_id) == UploadStatus.UPLOADING
    # the group's file is no file of the machine
    assert await catalog.get_status(TX, machine_id) is None
    # the tree follows the same rule
    tree: TreeNode = await catalog.get_tree(TX, machine_id, depth=1)
    by_id: dict[str, TreeNode] = {child.record.id: child for child in tree.linked}
    assert (tree.status, by_id[group_id].status) == (None, UploadStatus.UPLOADING)


def get_shape(node: TreeNode) -> dict[str, object]:
    """The records linked to ``node`` by id, nested; dicts compare without order."""
    return {child.record.id: get_shape(child) for child in node.linked}


async def test_the_tree_holds_every_record_below_once_per_parent():
    ograg: OgRagService = make_service()
    machine_id, group_id, cad_file_id = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    inner_id: str = await add_instance(ograg, "Gripper:1", group_id, partOf=root_id)
    await ograg.upsert_record(
        ITEM_ID,
        {
            "@type": "KnowledgeItem",
            "statement": "Chamfer the nest.",
            "buckets": ["buildAndService", "costAndTime"],
            "appliesToInstance": [inner_id],
            "appliesToMachine": [machine_id],
        },
    )
    catalog: CatalogService = make_catalog(ograg)

    tree: TreeNode = await catalog.get_tree(TX, machine_id)
    inner: dict[str, object] = {inner_id: {ITEM_ID: {}}}
    # the instances hang below the machine and below their group
    assert get_shape(tree) == {
        cad_file_id: {},
        group_id: {root_id: inner, **inner},
        root_id: inner,
        ITEM_ID: {},
    }
    assert [child.file for child in tree.linked if child.record.id == cad_file_id] == [
        True
    ]

    shallow: TreeNode = await catalog.get_tree(TX, root_id, depth=1)
    assert get_shape(shallow) == {inner_id: {}}
    with pytest.raises(NotFoundError):
        await catalog.get_tree(TX, "missing")


async def test_a_tree_without_depth_stops_at_the_catalog_depth_limit(
    monkeypatch: pytest.MonkeyPatch,
):
    ograg: OgRagService = make_service()
    machine_id, _, _ = await create_tree(ograg)
    catalog: CatalogService = make_catalog(ograg)
    monkeypatch.setattr(catalog_service_module, "MAX_CATALOG_DEPTH", 1)

    tree: TreeNode = await catalog.get_tree(TX, machine_id)

    assert tree.linked
    assert all(not child.linked for child in tree.linked)


async def test_the_ancestors_lead_up_to_the_top_once_per_parent():
    ograg: OgRagService = make_service()
    machine_id, group_id, _ = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    inner_id: str = await add_instance(ograg, "Gripper:1", group_id, partOf=root_id)
    await ograg.upsert_record(
        ITEM_ID,
        {
            "@type": "KnowledgeItem",
            "statement": "Chamfer the nest.",
            "buckets": ["buildAndService", "costAndTime"],
            "appliesToInstance": [inner_id],
            "appliesToMachine": [machine_id],
        },
    )
    catalog: CatalogService = make_catalog(ograg)

    ancestors: TreeNode = await catalog.get_ancestors(TX, ITEM_ID)
    group: dict[str, object] = {group_id: {machine_id: {}}}
    assert get_shape(ancestors) == {
        inner_id: {root_id: {machine_id: {}, **group}, **group},
        machine_id: {},
    }
    near: TreeNode = await catalog.get_ancestors(TX, ITEM_ID, depth=1)
    assert get_shape(near) == {inner_id: {}, machine_id: {}}
    with pytest.raises(NotFoundError):
        await catalog.get_ancestors(TX, "missing")


async def test_a_record_never_appears_below_itself():
    """Old data may hold a loop: the tree stops where it would repeat an ancestor."""
    ograg: OgRagService = make_service()
    machine_id, _, _ = await create_tree(ograg)
    first: Record = Record(
        "AI-A",
        "AssemblyInstance",
        {"name": "A"},
        {},
        "v0",
        (Link("rootOf", machine_id), Link("partOf", "AI-B")),
    )
    second: Record = Record(
        "AI-B", "AssemblyInstance", {"name": "B"}, {}, "v0", (Link("partOf", "AI-A"),)
    )
    await ograg.store.save_records([first, second])

    tree: TreeNode = await make_catalog(ograg).get_tree(TX, machine_id)

    assert get_shape(tree)["AI-A"] == {"AI-B": {}}
    ancestors: TreeNode = await make_catalog(ograg).get_ancestors(TX, "AI-A")
    assert get_shape(ancestors) == {machine_id: {}, "AI-B": {}}
    # a loop of deleteWithParent links can't be sorted: only the record itself is deleted
    assert [rec.id for rec in await get_tree_to_delete(ograg, TX, machine_id)] == [
        machine_id
    ]


async def test_a_record_with_another_parent_left_is_kept_with_what_hangs_below_it():
    onto: Ontology = load_ontology()
    part_of: Property = replace(
        onto.properties["AssemblyInstance", "partOf"], multi_value=True
    )
    ograg: OgRagService = make_service(onto.copy_with_changes(add=[part_of]))
    machine_id, group_id, _ = await create_tree(ograg)
    root_id: str = await add_instance(ograg, "Tray:1", group_id, rootOf=machine_id)
    first_id: str = await add_instance(ograg, "Gripper:1", group_id, partOf=[root_id])
    second_id: str = await add_instance(ograg, "Feeder:1", group_id, partOf=[root_id])
    shared_id: str = await add_instance(
        ograg, "Shared:1", group_id, partOf=[first_id, second_id]
    )
    below_id: str = await add_instance(ograg, "Below:1", group_id, partOf=[shared_id])

    tree: list[Record] = await get_tree_to_delete(ograg, TX, first_id)
    assert [rec.id for rec in tree] == [first_id]
    await delete_tree(ograg, TX, tree)
    shared: Record = await get_record(ograg, TX, shared_id)
    assert shared.graph["partOf"] == [second_id] and not shared.review

    # once the last such parent goes, it goes too, with what hangs below it
    whole: list[Record] = await get_tree_to_delete(ograg, TX, machine_id)
    assert {rec.id for rec in whole} >= {second_id, shared_id, below_id}


def cad_model(*roots: str) -> CadModel:
    """Each root is a frame holding one screw."""
    screw_box = BoundingBox((0, 0, 0), (0.01, 0.01, 0.01))
    occurrences: list[CadOccurrence] = []
    for root in roots:
        occurrences += [
            CadOccurrence(root, "frame", None, "Frame", root),
            CadOccurrence(f"{root}/1", "screw", root, "Screw", None),
        ]
    return CadModel(
        source_name="cell.step",
        definitions={
            "frame": CadDefinition("frame", "Frame", screw_box),
            "screw": CadDefinition("screw", "Screw", screw_box),
        },
        occurrences=occurrences,
    )


async def test_an_import_stores_the_tree_under_the_cad_files_machine():
    ograg: OgRagService = make_service()
    machine_id, _, cad_file_id = await create_tree(ograg)
    await update_record(ograg, TX, machine_id, {"customer": "ACME"})
    before: Record = await get_record(ograg, TX, machine_id)

    warnings: list[str] = await make_catalog(ograg).import_cad_file_tree(
        TX, cad_file_id, cad_model("A")
    )

    assert warnings == []
    machine: Record = await get_record(ograg, TX, machine_id)
    assert machine.version == before.version
    assert machine.graph["customer"] == "ACME"
    assert "properties" not in machine.input
    tree: TreeNode = await make_catalog(ograg).get_tree(TX, machine_id)
    (root,) = [node for node in tree.linked if node.record.cls == "AssemblyInstance"]
    assert root.record.graph["name"] == "A"
    assert [node.record.graph["name"] for node in root.linked] == ["Screw"]


@pytest.mark.parametrize(
    ("first", "second"),
    [(("A",), ("B",)), ((), ("B", "C"))],
    ids=["machine_has_a_tree", "several_roots"],
)
async def test_an_import_is_refused_as_a_whole(
    first: tuple[str, ...], second: tuple[str, ...]
):
    ograg: OgRagService = make_service()
    _, _, cad_file_id = await create_tree(ograg)
    catalog: CatalogService = make_catalog(ograg)
    if first:
        await catalog.import_cad_file_tree(TX, cad_file_id, cad_model(*first))
    stored: list[Record] = await catalog.get_records(TX)

    with pytest.raises(ParentLimitError):
        await catalog.import_cad_file_tree(TX, cad_file_id, cad_model(*second))

    assert await catalog.get_records(TX) == stored
