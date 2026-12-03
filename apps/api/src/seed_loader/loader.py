"""Loads a seed knowledge set onto an uploaded machine through the records API.

Groups are found by their CAD definition name (``identifier``), the machine by its identifier or name.
No database id is read from the seed file. Besides ``appliesTo`` and ``appliesToMachine``, each item is
linked to the instances placing its groups, or to the machine's root instance, so the machine page shows
it. An item whose statement the machine already has is not posted again; it only gets missing instance
links, so a second run changes nothing.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx2

from services.json_types import JsonObject, JsonValue

SEED_FORMAT: str = "eka-seed-knowledge/v1"
RECORDS_PATH: str = "/v1/records"

# record JSON keys
ID_KEY: str = "@id"
TYPE_KEY: str = "@type"
IDENTIFIER_KEY: str = "identifier"
NAME_KEY: str = "name"
PROPERTIES_KEY: str = "properties"
STATEMENT_KEY: str = "statement"

# keys of the POST / PATCH response
WRITTEN_ID_KEY: str = "id"
WARNINGS_KEY: str = "warnings"

# ontology classes and links the loader reads and writes
MACHINE_CLASS: str = "Machine"
GROUP_CLASS: str = "AssemblyGroup"
INSTANCE_CLASS: str = "AssemblyInstance"
KNOWLEDGE_CLASS: str = "KnowledgeItem"
GROUP_LINK: str = "appliesTo"
MACHINE_LINK: str = "appliesToMachine"
# The ontology means appliesToInstance for one placement only. The machine page lists knowledge by
# instance, so items are also linked to every instance of their groups until it shows group items too.
INSTANCE_LINK: str = "appliesToInstance"
INSTANCE_OF_LINK: str = "instanceOf"
ROOT_OF_LINK: str = "rootOf"
KNOWLEDGE_LINKS: tuple[str, ...] = (GROUP_LINK, MACHINE_LINK, INSTANCE_LINK)

# query parameters of GET /records
CLASS_PARAM: str = "cls"
PARENT_PARAM: str = "parentId"

# seed file keys
SEED_FORMAT_KEY: str = "format"
SEED_MACHINE_KEY: str = "machine"
SEED_ITEMS_KEY: str = "items"
SEED_ID_KEY: str = "id"
MISSING_SEED_ID: str = "<no id>"
# seed fields with no place in a record yet are dropped, see README "Seed knowledge"
KEPT_FIELDS: tuple[str, ...] = ("itemType", PROPERTIES_KEY)
DRY_RUN_ID_PREFIX: str = "dry-run-"


class SeedError(Exception):
    """The seed file or the machine it is loaded onto cannot be used."""


@dataclass(frozen=True)
class SeedFile:
    machine: str | None
    """Identifier or name of the machine the items are about."""

    items: list[JsonObject]


@dataclass(frozen=True)
class MachineRecords:
    """Record ids on the machine the items are loaded onto."""

    machine_id: str
    group_ids: dict[str, str]
    """Assembly group ids by CAD definition name."""

    instance_ids: dict[str, list[str]]
    """Instance ids by the id of the group they place, the machine's root instance under the machine id."""


@dataclass(frozen=True)
class Failure:
    seed_id: str
    reason: str


@dataclass
class LoadResult:
    posted: list[str] = field(default_factory=list)
    """Seed ids posted, or that would be posted in a dry run."""

    linked: list[str] = field(default_factory=list)
    """Seed ids already there that got missing instance links."""

    skipped: list[str] = field(default_factory=list)
    """Seed ids already there with every link."""

    failed: list[Failure] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    """Validation drops the API reported, prefixed with the seed id."""


def read_seed(path: Path) -> SeedFile:
    try:
        data: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SeedError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict) or data.get(SEED_FORMAT_KEY) != SEED_FORMAT:
        raise SeedError(f"{path} is not a {SEED_FORMAT} file")
    items: JsonValue = data.get(SEED_ITEMS_KEY)
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise SeedError(f"{path} has no list of items")
    machine: JsonValue = data.get(SEED_MACHINE_KEY)
    identifier: JsonValue = (
        machine.get(IDENTIFIER_KEY) if isinstance(machine, dict) else None
    )
    return SeedFile(
        machine=identifier if isinstance(identifier, str) else None,
        items=[i for i in items if isinstance(i, dict)],
    )


def to_record(item: Mapping[str, JsonValue], machine: MachineRecords) -> JsonObject:
    """Returns the ``KnowledgeItem`` body for ``POST /records``.

    ``appliesTo: [names]`` becomes group ids and ``appliesToMachine: true`` the machine id.
    ``appliesToInstance`` holds every instance of those groups, or the machine's root instance.
    """
    seed_id: str = _seed_id(item)
    if not _statement(item):
        raise SeedError(f"{seed_id}: has no statement")
    record: JsonObject = {TYPE_KEY: KNOWLEDGE_CLASS}
    record.update({key: item[key] for key in KEPT_FIELDS if key in item})

    names: JsonValue = item.get(GROUP_LINK, [])
    if not isinstance(names, list):
        raise SeedError(f"{seed_id}: {GROUP_LINK} is not a list")
    unknown: list[str] = [str(n) for n in names if n not in machine.group_ids]
    if unknown:
        raise SeedError(f"{seed_id}: no assembly group named {', '.join(unknown)}")
    parent_ids: list[str] = [machine.group_ids[str(n)] for n in names]
    if parent_ids:
        record[GROUP_LINK] = list[JsonValue](parent_ids)
    if item.get(MACHINE_LINK) is True:
        record[MACHINE_LINK] = [machine.machine_id]
        parent_ids.append(machine.machine_id)
    if not parent_ids:
        raise SeedError(f"{seed_id}: applies to neither a group nor the machine")
    instances: list[str] = [
        i for parent in parent_ids for i in machine.instance_ids.get(parent, [])
    ]
    if instances:
        record[INSTANCE_LINK] = list[JsonValue](sorted(set(instances)))
    return record


def load(
    client: httpx2.Client,
    seed: SeedFile,
    machine: str | None = None,
    dry_run: bool = False,
) -> LoadResult:
    """Posts the seed items onto ``machine``, or the machine the seed file names.

    Raises:
        SeedError: no machine given, or none or several machines match. Nothing is posted then.
    """
    wanted: str | None = machine or seed.machine
    if wanted is None:
        raise SeedError("the seed file names no machine, pass --machine")
    records: MachineRecords = _find_records(client, _find_machine(client, wanted))
    existing: dict[str, JsonObject] = _existing_items(client, records)

    result = LoadResult()
    for item in seed.items:
        seed_id: str = _seed_id(item)
        statement: str = _statement(item)
        try:
            record: JsonObject = to_record(item, records)
        except SeedError as error:
            result.failed.append(Failure(seed_id, str(error)))
            continue
        there: JsonObject | None = existing.get(statement)
        if there is None:
            written_id: str | None = _write(
                client, result, seed_id, dry_run, "POST", RECORDS_PATH, record
            )
            if written_id is not None:
                result.posted.append(seed_id)
                # an item of the same statement later in the file is then patched, not posted
                existing[statement] = {**record, ID_KEY: written_id}
            continue
        have: set[str] = set(_ids(there.get(INSTANCE_LINK)))
        missing: set[str] = set(_ids(record.get(INSTANCE_LINK))) - have
        if not missing:
            result.skipped.append(seed_id)
            continue
        # merge patch replaces lists whole: send the links it has and the missing ones
        links: list[JsonValue] = list[JsonValue](sorted(have | missing))
        path: str = f"{RECORDS_PATH}/{there[ID_KEY]}"
        changes: JsonObject = {INSTANCE_LINK: links}
        if _write(client, result, seed_id, dry_run, "PATCH", path, changes):
            result.linked.append(seed_id)
            there[INSTANCE_LINK] = links
    return result


def _write(
    client: httpx2.Client,
    result: LoadResult,
    seed_id: str,
    dry_run: bool,
    method: str,
    path: str,
    body: JsonObject,
) -> str | None:
    """Sends ``body``, unless ``dry_run``.

    Returns:
        id of the written record, a placeholder in a dry run, ``None`` when refused (added to ``result.failed``).
    """
    if dry_run:
        return f"{DRY_RUN_ID_PREFIX}{seed_id}"
    response: httpx2.Response = client.request(method, path, json=body)
    if not response.is_success:
        reason: str = f"{response.status_code} {response.text}"
        result.failed.append(Failure(seed_id, reason))
        return None
    written: JsonValue = response.json()
    written_id: JsonValue = (
        written.get(WRITTEN_ID_KEY) if isinstance(written, dict) else None
    )
    if not isinstance(written, dict) or not isinstance(written_id, str):
        result.failed.append(Failure(seed_id, f"unexpected response {written!r}"))
        return None
    result.warnings += [f"{seed_id}: {w}" for w in _ids(written.get(WARNINGS_KEY))]
    return written_id


def _find_machine(client: httpx2.Client, wanted: str) -> str:
    machines: list[JsonObject] = _get_records(client, {CLASS_PARAM: MACHINE_CLASS})
    for key in (IDENTIFIER_KEY, NAME_KEY):
        found: list[JsonObject] = [m for m in machines if m.get(key) == wanted]
        if len(found) > 1:
            raise SeedError(f"{len(found)} machines have the {key} {wanted}")
        if found:
            return str(found[0][ID_KEY])
    raise SeedError(f"no machine has the identifier or name {wanted}; upload it first")


def _find_records(client: httpx2.Client, machine_id: str) -> MachineRecords:
    groups: list[JsonObject] = _get_records(
        client, {CLASS_PARAM: GROUP_CLASS, PARENT_PARAM: machine_id}
    )
    group_ids: dict[str, str] = {
        str(g[IDENTIFIER_KEY]): str(g[ID_KEY]) for g in groups if g.get(IDENTIFIER_KEY)
    }
    parents: set[str] = {machine_id, *group_ids.values()}
    instance_ids: dict[str, list[str]] = {}
    for instance in _get_records(client, {CLASS_PARAM: INSTANCE_CLASS}):
        for key in (INSTANCE_OF_LINK, ROOT_OF_LINK):
            for parent in _ids(instance.get(key)):
                if parent in parents:
                    instance_ids.setdefault(parent, []).append(str(instance[ID_KEY]))
    return MachineRecords(machine_id, group_ids, instance_ids)


def _existing_items(
    client: httpx2.Client, machine: MachineRecords
) -> dict[str, JsonObject]:
    """Knowledge items linked to the machine, its groups or their instances, by statement."""
    targets: set[str] = {machine.machine_id, *machine.group_ids.values()}
    for instances in machine.instance_ids.values():
        targets.update(instances)
    found: dict[str, JsonObject] = {}
    for item in _get_records(client, {CLASS_PARAM: KNOWLEDGE_CLASS}):
        links: list[str] = [
            link for key in KNOWLEDGE_LINKS for link in _ids(item.get(key))
        ]
        statement: str = _statement(item)
        # without a statement an item cannot be matched, so it is never taken as the same item
        if statement and targets.intersection(links):
            found.setdefault(statement, item)
    return found


def _get_records(client: httpx2.Client, params: dict[str, str]) -> list[JsonObject]:
    response: httpx2.Response = client.get(RECORDS_PATH, params=params)
    response.raise_for_status()
    records: JsonValue = response.json()
    if not isinstance(records, list):
        raise SeedError(f"GET {RECORDS_PATH} returned no list of records")
    return [record for record in records if isinstance(record, dict)]


def _ids(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value] if isinstance(value, list) else []


def _seed_id(item: Mapping[str, JsonValue]) -> str:
    return str(item.get(SEED_ID_KEY, MISSING_SEED_ID))


def _statement(item: Mapping[str, JsonValue]) -> str:
    properties: JsonValue = item.get(PROPERTIES_KEY)
    statement: JsonValue = (
        properties.get(STATEMENT_KEY) if isinstance(properties, dict) else None
    )
    return statement.strip() if isinstance(statement, str) else ""
