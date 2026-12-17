from typing import Any

from fakes import load_document
from fastapi.testclient import TestClient
from httpx2 import Response

ONTOLOGY_URL: str = "/api/v1/ontology/schema"
CLASS_KEYS: set[str] = {
    "displayName",
    "comment",
    "record",
    "anchor",
    "file",
    "guideline",
    "extractable",
    "properties",
}
PROPERTY_KEYS: set[str] = {
    "range",
    "displayName",
    "comment",
    "enum",
    "multiValue",
    "required",
    "link",
    "edge",
    "deleteWithParent",
    "maxPerParent",
    "nested",
    "identity",
    "search",
}


def test_the_ontology_describes_every_class_with_stable_keys(client: TestClient):
    response: Response = client.get(ONTOLOGY_URL)
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["version"]
    classes: dict[str, Any] = body["classes"]
    assert list(classes) == sorted(classes)
    for cls, description in classes.items():
        assert set(description) == CLASS_KEYS, cls
        for prop in description["properties"].values():
            assert set(prop) == PROPERTY_KEYS, cls


def test_the_ontology_tells_files_and_dependents(client: TestClient):
    classes: dict[str, Any] = client.get(ONTOLOGY_URL).json()["classes"]
    cad_file: dict[str, Any] = classes["CadFile"]
    assert cad_file["file"] and cad_file["record"]
    part_of: dict[str, Any] = cad_file["properties"]["partOf"]
    assert (
        part_of["range"],
        part_of["edge"],
        part_of["deleteWithParent"],
        part_of["maxPerParent"],
    ) == ("Machine", "parent", True, 1)
    assert classes["CadFile"]["properties"]["name"]["edge"] is None
    assert not classes["AssemblyProperties"]["record"]
    assert classes["Guideline"]["guideline"]
    assert part_of["multiValue"] is False
    assert part_of["required"] is True
    assert classes["Machine"]["properties"]["identifier"]["required"] is False
    assert classes["AssemblyGroup"]["properties"]["identifier"]["required"] is True
    assert classes["KnowledgeItem"]["properties"]["appliesTo"]["multiValue"] is True
    buckets: dict[str, Any] = next(
        p for p in load_document()["@graph"] if p["@id"] == "og:buckets"
    )
    expected: list[dict[str, str]] = [
        {
            "id": entry["id"].strip(),
            "displayName": entry["displayName"].strip(),
            "comment": entry.get("comment", ""),
        }
        for entry in buckets["enum"]
    ]
    for cls in ("KnowledgeItem", "Guideline"):
        prop: dict[str, Any] = classes[cls]["properties"]["buckets"]
        assert prop["multiValue"] is True
        assert prop["enum"] == expected
    assert client.get("/api/v1/ontology/buckets").json() == expected
