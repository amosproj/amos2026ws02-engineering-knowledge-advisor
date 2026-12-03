import json
from pathlib import Path

import httpx2
import pytest

from seed_loader.loader import (
    SEED_FORMAT,
    LoadResult,
    MachineRecords,
    SeedError,
    SeedFile,
    load,
    read_seed,
    to_record,
)
from services.json_types import JsonObject, JsonValue

MACHINE: JsonObject = {
    "@id": "m1",
    "@type": "Machine",
    "name": "Cell",
    "identifier": "TEF",
}
GROUPS: list[JsonObject] = [
    {"@id": "g1", "@type": "AssemblyGroup", "identifier": "G01", "definedIn": "m1"},
    {"@id": "g2", "@type": "AssemblyGroup", "identifier": "G02", "definedIn": "m1"},
]
INSTANCES: list[JsonObject] = [
    {"@id": "root", "name": "G00", "rootOf": "m1"},
    {"@id": "i1", "name": "G01:1", "instanceOf": "g1", "partOf": "root"},
    {"@id": "i2a", "name": "G02:1", "instanceOf": "g2", "partOf": "root"},
    {"@id": "i2b", "name": "G02:2", "instanceOf": "g2", "partOf": "root"},
    # another machine's instance of an unrelated group
    {"@id": "other", "name": "X:1", "instanceOf": "gx", "partOf": "root2"},
]
RECORDS = MachineRecords(
    machine_id="m1",
    group_ids={"G01": "g1", "G02": "g2"},
    instance_ids={"m1": ["root"], "g1": ["i1"], "g2": ["i2a", "i2b"]},
)


class FakeApi:
    """In-memory ``/v1/records``: answers the requests the loader sends and records writes."""

    def __init__(
        self, machines: list[JsonObject], items: list[JsonObject] | None = None
    ) -> None:
        self.machines = machines
        self.items: list[JsonObject] = items or []
        self.posted: list[JsonObject] = []
        self.patched: dict[str, JsonObject] = {}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        written = {"warnings": [], "version": "2"}
        if request.method == "POST":
            assert request.url.path == "/v1/records"
            self.posted.append(json.loads(request.content))
            return httpx2.Response(201, json={"id": f"ki{len(self.posted)}", **written})
        if request.method == "PATCH":
            record_id: str = request.url.path.removeprefix("/v1/records/")
            self.patched[record_id] = json.loads(request.content)
            return httpx2.Response(200, json={"id": record_id, **written})
        assert request.url.path == "/v1/records"
        cls: str | None = request.url.params.get("cls")
        parent: str | None = request.url.params.get("parentId")
        if cls == "Machine":
            return httpx2.Response(200, json=self.machines)
        if cls == "AssemblyGroup":
            return httpx2.Response(
                200, json=[g for g in GROUPS if g["definedIn"] == parent]
            )
        if cls == "AssemblyInstance":
            return httpx2.Response(200, json=INSTANCES)
        if cls == "KnowledgeItem":
            return httpx2.Response(200, json=self.items)
        return httpx2.Response(422)

    def client(self) -> httpx2.Client:
        return httpx2.Client(
            base_url="http://api", transport=httpx2.MockTransport(self.handle)
        )


def _seed(*items: JsonObject, machine: str | None = "TEF") -> SeedFile:
    return SeedFile(machine=machine, items=list(items))


def _item(seed_id: str, statement: str, **links: JsonValue) -> JsonObject:
    return {
        "id": seed_id,
        "itemType": "requirement",
        "author": "Someone",
        "source": {"id": "kr", "at": ["1:00"]},
        "properties": {"statement": statement, "confidence": "rule of thumb"},
        **links,
    }


def test_read_seed_reads_machine_and_items(tmp_path: Path) -> None:
    path: Path = tmp_path / "seed.json"
    seed_json: JsonObject = {
        "format": SEED_FORMAT,
        "machine": {"identifier": "TEF", "cadFile": "TEF.stp"},
        "sources": {},
        "items": [_item("s1", "x", appliesToMachine=True)],
    }
    path.write_text(json.dumps(seed_json))
    seed: SeedFile = read_seed(path)
    assert seed.machine == "TEF"
    assert [item["id"] for item in seed.items] == ["s1"]


def test_read_seed_refuses_other_format(tmp_path: Path) -> None:
    path: Path = tmp_path / "seed.json"
    path.write_text(json.dumps({"format": "other/v2", "items": []}))
    with pytest.raises(SeedError, match=SEED_FORMAT):
        read_seed(path)


def test_to_record_links_groups_and_their_instances() -> None:
    record: JsonObject = to_record(
        _item("s1", "Frame is welded.", appliesTo=["G01", "G02"]), RECORDS
    )
    assert record == {
        "@type": "KnowledgeItem",
        "itemType": "requirement",
        "properties": {"statement": "Frame is welded.", "confidence": "rule of thumb"},
        "appliesTo": ["g1", "g2"],
        "appliesToInstance": ["i1", "i2a", "i2b"],
    }


def test_to_record_links_machine_and_root_instance() -> None:
    record: JsonObject = to_record(
        _item("s1", "Cell is transportable.", appliesToMachine=True), RECORDS
    )
    assert record["appliesToMachine"] == ["m1"]
    assert record["appliesToInstance"] == ["root"]
    assert "appliesTo" not in record


def test_to_record_refuses_unknown_group() -> None:
    with pytest.raises(SeedError, match="G99"):
        to_record(_item("s1", "x", appliesTo=["G99"]), RECORDS)


def test_read_seed_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SeedError, match="cannot read"):
        read_seed(tmp_path / "missing.json")


def test_read_seed_reports_broken_json(tmp_path: Path) -> None:
    path: Path = tmp_path / "seed.json"
    path.write_text('{"format":')
    with pytest.raises(SeedError, match="cannot read"):
        read_seed(path)


def test_to_record_refuses_item_without_statement() -> None:
    item: JsonObject = _item("s1", "  ", appliesToMachine=True)
    with pytest.raises(SeedError, match="s1: has no statement"):
        to_record(item, RECORDS)


def test_to_record_refuses_item_without_link() -> None:
    with pytest.raises(SeedError, match="s1"):
        to_record(_item("s1", "x"), RECORDS)


def test_load_posts_items_linked_by_ids() -> None:
    api = FakeApi([MACHINE])
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "Cell is transportable.", appliesToMachine=True),
            _item("s2", "Frame is welded.", appliesTo=["G02"]),
        ),
    )
    assert result.posted == ["s1", "s2"]
    assert api.posted[0]["appliesToMachine"] == ["m1"]
    assert api.posted[0]["appliesToInstance"] == ["root"]
    assert api.posted[1]["appliesTo"] == ["g2"]
    assert api.posted[1]["appliesToInstance"] == ["i2a", "i2b"]


def test_load_finds_machine_by_name_when_identifier_differs() -> None:
    api = FakeApi([{**MACHINE, "identifier": None, "name": "TEF"}])
    result: LoadResult = load(
        api.client(), _seed(_item("s1", "x", appliesToMachine=True))
    )
    assert result.posted == ["s1"]


def test_load_stops_when_machine_missing() -> None:
    api = FakeApi([MACHINE])
    with pytest.raises(SeedError, match="OTHER"):
        load(api.client(), _seed(_item("s1", "x", appliesToMachine=True)), "OTHER")
    assert api.posted == []


def test_load_stops_when_machine_ambiguous() -> None:
    api = FakeApi([MACHINE, {**MACHINE, "@id": "m2"}])
    with pytest.raises(SeedError, match="2 machines"):
        load(api.client(), _seed(_item("s1", "x", appliesToMachine=True)))
    assert api.posted == []


def test_load_skips_items_already_there_with_every_link() -> None:
    existing: list[JsonObject] = [
        {
            "@id": "k1",
            "properties": {"statement": "On group."},
            "appliesTo": ["g2"],
            "appliesToInstance": ["i2a", "i2b"],
        },
    ]
    api = FakeApi([MACHINE], existing)
    result: LoadResult = load(
        api.client(), _seed(_item("s1", "On group.", appliesTo=["G02"]))
    )
    assert result.skipped == ["s1"]
    assert api.posted == [] and api.patched == {}


def test_load_adds_missing_instance_links_to_items_already_there() -> None:
    existing: list[JsonObject] = [
        {"@id": "k1", "properties": {"statement": "On group."}, "appliesTo": ["g2"]},
        {
            "@id": "k2",
            "properties": {"statement": "On machine."},
            "appliesToMachine": ["m1"],
            "appliesToInstance": ["other"],
        },
    ]
    api = FakeApi([MACHINE], existing)
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "On group.", appliesTo=["G02"]),
            _item("s2", "On machine.", appliesToMachine=True),
        ),
    )
    assert result.linked == ["s1", "s2"]
    assert api.posted == []
    assert api.patched == {
        "k1": {"appliesToInstance": ["i2a", "i2b"]},
        "k2": {"appliesToInstance": ["other", "root"]},  # keeps the link it had
    }


def test_load_ignores_items_of_other_machines() -> None:
    elsewhere: JsonObject = {
        "@id": "k9",
        "properties": {"statement": "Same words."},
        "appliesTo": ["gx"],
    }
    api = FakeApi([MACHINE], [elsewhere])
    result: LoadResult = load(
        api.client(), _seed(_item("s1", "Same words.", appliesTo=["G01"]))
    )
    assert result.posted == ["s1"]


def test_load_reports_unknown_group_and_continues() -> None:
    api = FakeApi([MACHINE])
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "Bad.", appliesTo=["G99"]),
            _item("s2", "Good.", appliesTo=["G01"]),
        ),
    )
    assert [failure.seed_id for failure in result.failed] == ["s1"]
    assert result.posted == ["s2"]


def test_load_reports_rejected_post() -> None:
    api = FakeApi([MACHINE])

    def reject(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(422, json={"detail": "Does not fit ontology."})
        return api.handle(request)

    client = httpx2.Client(
        base_url="http://api", transport=httpx2.MockTransport(reject)
    )
    result: LoadResult = load(client, _seed(_item("s1", "x", appliesToMachine=True)))
    assert result.posted == []
    assert "422" in result.failed[0].reason


def test_load_dry_run_writes_nothing() -> None:
    existing: list[JsonObject] = [
        {"@id": "k1", "properties": {"statement": "Old."}, "appliesTo": ["g1"]},
    ]
    api = FakeApi([MACHINE], existing)
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "New.", appliesToMachine=True),
            _item("s2", "Old.", appliesTo=["G01"]),
        ),
        dry_run=True,
    )
    assert result.posted == ["s1"]
    assert result.linked == ["s2"]
    assert api.posted == [] and api.patched == {}


def test_load_needs_machine() -> None:
    api = FakeApi([MACHINE])
    with pytest.raises(SeedError, match="--machine"):
        load(api.client(), _seed(machine=None))


def test_load_links_an_item_repeated_in_the_file_instead_of_posting_it_twice() -> None:
    api = FakeApi([MACHINE])
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "Same.", appliesTo=["G01"]),
            _item("s2", "Same.", appliesTo=["G02"]),
            _item("s3", "Same.", appliesTo=["G01", "G02"]),
        ),
    )
    assert result.posted == ["s1"]
    assert result.linked == ["s2"]
    assert result.skipped == ["s3"]
    assert api.patched == {"ki1": {"appliesToInstance": ["i1", "i2a", "i2b"]}}


def test_load_dry_run_handles_an_item_repeated_in_the_file() -> None:
    api = FakeApi([MACHINE])
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "Same.", appliesTo=["G01"]),
            _item("s2", "Same.", appliesTo=["G02"]),
        ),
        dry_run=True,
    )
    assert (result.posted, result.linked) == (["s1"], ["s2"])
    assert api.posted == [] and api.patched == {}


def test_load_does_not_match_items_without_statement() -> None:
    no_statement: JsonObject = {
        "@id": "k0",
        "properties": {"statement": ""},
        "appliesTo": ["g1"],
    }
    api = FakeApi([MACHINE], [no_statement])
    result: LoadResult = load(
        api.client(),
        _seed(
            _item("s1", "", appliesTo=["G01"]),
            _item("s2", "Real.", appliesTo=["G01"]),
        ),
    )
    assert [failure.seed_id for failure in result.failed] == ["s1"]
    assert result.posted == ["s2"]
    assert api.patched == {}
