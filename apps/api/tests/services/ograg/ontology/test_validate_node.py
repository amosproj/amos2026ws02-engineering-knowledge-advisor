from typing import Any

import pytest
from fakes import build_ontology_with, load_ontology
from helpers import assert_mentions

from services import JsonObject, JsonValue, Link
from services.ograg.ontology import Ontology
from services.ograg.service import RecordError

GROUP_ID: str = "AG-1"
OTHER_GROUP_ID: str = "AG-2"
ITEM_ID: str = "KI-1"
MACHINE_NAME: str = "Robot cell"
GROUP_NAME: str = "Gripper"
GROUP: JsonObject = {
    "@type": "AssemblyGroup",
    "name": GROUP_NAME,
    "identifier": GROUP_ID,
    "definedIn": "M-1",
}
UNSTORABLE_NAME: str = "nul \x00 byte"


def validate_payload(payload: JsonValue) -> tuple[dict[str, Any], list[str]]:
    return load_ontology().validate_node(
        {
            **GROUP,
            "properties": {"sizeX": payload},
        }
    )


def test_links_are_kept_as_ids():
    onto: Ontology = load_ontology()
    graph, warnings = onto.validate_node(
        {
            "@type": "KnowledgeItem",
            "@id": ITEM_ID,
            "statement": "Chamfer the nest.",
            "appliesTo": [GROUP_ID, {"@id": OTHER_GROUP_ID}, GROUP_ID],
            "buckets": ["safety", "process", "safety"],
        },
        "KnowledgeItem",
    )
    assert warnings == []
    assert graph["appliesTo"] == [GROUP_ID, OTHER_GROUP_ID]
    assert graph["buckets"] == ["safety", "process"]
    assert onto.is_link(onto.properties[("KnowledgeItem", "appliesTo")])
    # A nested node, not a record:
    assert not onto.is_link(onto.properties[("AssemblyGroup", "properties")])
    expected: list[Link] = [
        Link("appliesTo", GROUP_ID),
        Link("appliesTo", OTHER_GROUP_ID),
    ]
    assert onto.get_links(graph) == expected
    with pytest.raises(RecordError, match="appliesTo requires a list"):
        onto.validate_node({**graph, "appliesTo": GROUP_ID})
    with pytest.raises(RecordError, match="definedIn requires a single value"):
        onto.validate_node({**GROUP, "definedIn": ["M-1"]})


def test_prefixed_types_and_keys_are_accepted():
    graph, warnings = load_ontology().validate_node(
        {"@type": "og:Machine", "og:name": MACHINE_NAME, "description": None}
    )
    assert (graph, warnings) == ({"@type": "Machine", "name": MACHINE_NAME}, [])


def test_unknown_properties_and_types_are_dropped_with_a_warning():
    onto: Ontology = load_ontology()
    graph: JsonObject
    warnings: list[str]
    graph, warnings = onto.validate_node({**GROUP, "colour": "red"})
    assert graph == GROUP
    assert len(warnings) == 1
    assert_mentions(warnings[0], "AssemblyGroup", "colour")

    unknown_graph, unknown_warnings = onto.validate_node(
        {"@type": "Spaceship", "name": "x"}
    )
    assert unknown_graph == {} and len(unknown_warnings) == 1
    assert_mentions(unknown_warnings[0], "Spaceship")


def test_simple_enum_values_are_matched_ignoring_case_and_others_refused() -> None:
    status: JsonObject = {
        "@id": "og:status",
        "@type": "rdf:Property",
        "domain": ["og:AssemblyGroup", "og:AssemblyProperties"],
        "range": "schema:Text",
        "enum": ["in review", "approved"],
        "og:multiValue": False,
    }
    onto: Ontology = build_ontology_with(status)
    graph: JsonObject
    warnings: list[str]
    graph, warnings = onto.validate_node(
        {
            **GROUP,
            "properties": {"status": "In Review"},
        }
    )
    nested: JsonValue = graph["properties"]
    assert isinstance(nested, dict) and nested["status"] == "in review"
    assert not warnings
    with pytest.raises(RecordError, match="status.*typo"):
        onto.validate_node({"@type": "AssemblyGroup", "status": "typo"})
    with pytest.raises(RecordError, match="status"):
        onto.validate_node({"@type": "AssemblyGroup", "status": ["approved"]})


@pytest.mark.parametrize(
    ("payload", "stored"),
    [
        (12, 12),
        ("12", 12),
        (" 12 ", 12),
        (12.5, 12.5),
        ("0.5", 0.5),
        (-3, -3),
        ("1e3", 1000.0),
    ],
)
def test_numbers_are_stored_as_numbers(payload: JsonValue, stored: float):
    graph, warnings = validate_payload(payload)
    assert warnings == []
    kept: JsonValue = graph["properties"]["sizeX"]
    assert kept == stored and type(kept) is type(stored)


def test_text_that_looks_like_a_number_stays_text():
    graph, _ = load_ontology().validate_node({"@type": "Machine", "name": "12"})
    assert graph["name"] == "12"


def test_strip_text():
    graph, warnings = load_ontology().validate_node(
        {"@type": "Machine", "name": f" {MACHINE_NAME}\n"}
    )
    assert (graph["name"], warnings) == (MACHINE_NAME, [])


@pytest.mark.parametrize("blank", ["  ", "\n\t"])
def test_drop_blank_text(blank: JsonValue):
    graph: JsonObject
    warnings: list[str]
    graph, warnings = validate_payload(blank)
    assert "properties" not in graph  # nothing else was left in it
    assert warnings == []


@pytest.mark.parametrize("payload", ["12 kg", "12,5", "nan", "inf", True])
def test_a_number_property_drops_what_is_no_number(payload: JsonValue):
    graph, warnings = validate_payload(payload)
    assert "properties" not in graph  # nothing else was left in it
    assert len(warnings) == 1
    assert_mentions(warnings[0], "sizeX", str(payload))


def test_text_is_kept_as_given_the_store_decides_what_it_can_store():
    graph, warnings = load_ontology().validate_node(
        {"@type": "Machine", "name": UNSTORABLE_NAME}
    )
    assert (graph["name"], warnings) == (UNSTORABLE_NAME, [])


def test_strip_nested_text_and_lists():
    note: JsonObject = {
        "@id": "og:note",
        "@type": "rdf:Property",
        "domain": "og:AssemblyProperties",
        "og:multiValue": True,
        "og:required": True,
        "range": "schema:Text",
    }
    onto: Ontology = build_ontology_with(note)
    with pytest.raises(RecordError, match="AssemblyProperties.note is required"):
        onto.validate_node({**GROUP, "properties": {"note": [" "]}})
    graph: JsonObject
    warnings: list[str]
    graph, warnings = onto.validate_node(
        {
            **GROUP,
            "properties": {"note": [" Small parts ", "  ", "Thin walls"]},
        }
    )
    nested: JsonValue = graph["properties"]
    assert isinstance(nested, dict) and warnings == []
    assert nested["note"] == ["Small parts", "Thin walls"]


def test_strip_links():
    graph, warnings = load_ontology().validate_node(
        {
            "@type": "KnowledgeItem",
            "statement": "Chamfer the nest.",
            "appliesTo": [f" {GROUP_ID} ", {"@id": f"{OTHER_GROUP_ID}  "}],
            "appliesToMachine": ["  "],
        },
        "KnowledgeItem",
    )
    assert graph["appliesTo"] == [GROUP_ID, OTHER_GROUP_ID]
    assert graph["appliesToMachine"] == graph["buckets"] == []
    assert len(warnings) == 1
    assert_mentions(warnings[0], "appliesToMachine")
