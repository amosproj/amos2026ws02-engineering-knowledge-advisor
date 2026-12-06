"""Import knowledge items (JSON Lines) onto a machine that was already uploaded through the app.

Each line is one item: ``appliesTo`` lists assembly groups by CAD definition name,
``appliesToMachine: true`` links the machine itself. Database ids are read from the API, never
from the file. An item that cannot be imported is printed and the next one is tried.
See ``apps/api/README.md``, section "Seed knowledge".

Usage:
    uv run --project apps/api python scripts/import_seed_data.py records.jsonl --machine <identifier or name> [--dry-run]
"""

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_API_URL: str = "http://localhost:8080/api"  # Docker Compose, via the web proxy
RECORDS_PATH: str = "/v1/records"
TIMEOUT_SECONDS: int = 30

ID_KEY: str = "@id"
TYPE_KEY: str = "@type"
IDENTIFIER_KEY: str = "identifier"
NAME_KEY: str = "name"
PROPERTIES_KEY: str = "properties"
STATEMENT_KEY: str = "statement"
ITEM_ID_KEY: str = "id"
WARNINGS_KEY: str = "warnings"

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
# fields with no place in a record yet (author, source, id) are dropped
KEPT_FIELDS: tuple[str, ...] = ("itemType", PROPERTIES_KEY)

# same shape as services.json_types in apps/api, without its pydantic dependency
type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)
type Record = dict[str, JsonValue]


class SeedError(Exception):
    """An item, or the machine, cannot be used."""


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url: str = base_url.rstrip("/")

    def records(self, **params: str) -> list[Record]:
        query: str = urllib.parse.urlencode(params)
        found: JsonValue = self._send("GET", f"{RECORDS_PATH}?{query}")
        if not isinstance(found, list):
            raise SeedError(f"GET {RECORDS_PATH} returned no list")
        return [r for r in found if isinstance(r, dict)]

    def post(self, record: Record) -> Record:
        written: JsonValue = self._send("POST", RECORDS_PATH, record)
        if not isinstance(written, dict):
            raise SeedError(f"unexpected response {written!r}")
        return written

    def _send(self, method: str, path: str, body: Record | None = None) -> JsonValue:
        data: bytes | None = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise SeedError(f"{error.code} {error.read().decode()}") from error


class Machine:
    """Ids of the machine, its assembly groups (by CAD definition name) and their instances."""

    def __init__(self, api: Api, wanted: str | None) -> None:
        self.id: str = _find_machine(api, wanted)
        groups: list[Record] = api.records(cls=GROUP_CLASS, parentId=self.id)
        self.group_ids: dict[str, str] = {
            str(g[IDENTIFIER_KEY]): str(g[ID_KEY])
            for g in groups
            if g.get(IDENTIFIER_KEY)
        }
        parents: set[str] = {self.id, *self.group_ids.values()}
        self.instance_ids: dict[str, list[str]] = {}
        for instance in api.records(cls=INSTANCE_CLASS):
            for key in (INSTANCE_OF_LINK, ROOT_OF_LINK):
                for parent in _ids(instance.get(key)):
                    if parent in parents:
                        self.instance_ids.setdefault(parent, []).append(
                            str(instance[ID_KEY])
                        )

    def statements(self, api: Api) -> set[str]:
        """Statements of the knowledge items already on the machine, its groups or instances."""
        targets: set[str] = {self.id, *self.group_ids.values()}
        for instances in self.instance_ids.values():
            targets.update(instances)
        return {
            _statement(item)
            for item in api.records(cls=KNOWLEDGE_CLASS)
            if _statement(item)
            and targets.intersection(
                i for key in KNOWLEDGE_LINKS for i in _ids(item.get(key))
            )
        }

    def to_record(self, item: Record) -> Record:
        """The ``KnowledgeItem`` body for ``POST /records``."""
        if not _statement(item):
            raise SeedError("has no statement")
        record: Record = {TYPE_KEY: KNOWLEDGE_CLASS}
        record.update({key: item[key] for key in KEPT_FIELDS if key in item})

        names: JsonValue = item.get(GROUP_LINK, [])
        if not isinstance(names, list):
            raise SeedError(f"{GROUP_LINK} is not a list")
        unknown: list[str] = [str(n) for n in names if n not in self.group_ids]
        if unknown:
            raise SeedError(f"no assembly group named {', '.join(unknown)}")
        parents: list[str] = [self.group_ids[str(n)] for n in names]
        if parents:
            record[GROUP_LINK] = list[JsonValue](parents)
        if item.get(MACHINE_LINK) is True:
            record[MACHINE_LINK] = [self.id]
            parents.append(self.id)
        if not parents:
            raise SeedError("applies to neither a group nor the machine")
        instances: set[str] = {i for p in parents for i in self.instance_ids.get(p, [])}
        if instances:
            record[INSTANCE_LINK] = list[JsonValue](sorted(instances))
        return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import knowledge items onto an uploaded machine."
    )
    parser.add_argument(
        "records", type=Path, help="knowledge items, one JSON object per line"
    )
    parser.add_argument(
        "--machine",
        help="identifier or name of the uploaded machine; without it, the machines are listed",
    )
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="API base URL")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be imported, post nothing",
    )
    args: argparse.Namespace = parser.parse_args(argv)

    api = Api(args.api_url)
    try:
        lines: list[str] = args.records.read_text(encoding="utf-8").splitlines()
        machine = Machine(api, args.machine)
        existing: set[str] = machine.statements(api)
    except (OSError, urllib.error.URLError, SeedError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    verb: str = "would import" if args.dry_run else "imported"
    counts: dict[str, int] = {verb: 0, "skipped": 0, "failed": 0}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        label: str = f"line {number}"
        try:
            item: JsonValue = json.loads(line)
            if not isinstance(item, dict):
                raise SeedError("is not a JSON object")
            label = f"line {number} ({item.get(ITEM_ID_KEY, 'no id')})"
            statement: str = _statement(item)
            targets: list[str] = _ids(item.get(GROUP_LINK))
            if item.get(MACHINE_LINK) is True:
                targets.append(f"machine {args.machine}")
            if statement in existing:
                print(
                    f"skipped {label} -> {', '.join(targets)}: already on the machine: {statement}"
                )
                counts["skipped"] += 1
                continue
            record: Record = machine.to_record(item)
            if not args.dry_run:
                written: Record = api.post(record)
                for warning in _ids(written.get(WARNINGS_KEY)):
                    print(f"warning {label}: {warning}")
            print(f"{verb} {label} -> {', '.join(targets)}: {statement}")
            existing.add(statement)
            counts[verb] += 1
        except (json.JSONDecodeError, urllib.error.URLError, SeedError) as error:
            print(f"failed {label}: {error}", file=sys.stderr)
            counts["failed"] += 1

    print(", ".join(f"{name} {count}" for name, count in counts.items()))
    return 1 if counts["failed"] else 0


def _find_machine(api: Api, wanted: str | None) -> str:
    machines: list[Record] = api.records(cls=MACHINE_CLASS)
    names: str = "\n".join(
        f"  {m.get(IDENTIFIER_KEY) or m.get(NAME_KEY)}" for m in machines
    )
    if wanted is None:
        raise SeedError(f"pass --machine, one of:\n{names}")
    for key in (IDENTIFIER_KEY, NAME_KEY):
        found: list[Record] = [m for m in machines if m.get(key) == wanted]
        if len(found) > 1:
            raise SeedError(
                f"{len(found)} machines have the {key} {wanted}. Machines:\n{names}"
            )
        if found:
            return str(found[0][ID_KEY])
    raise SeedError(
        f"no machine has the identifier or name {wanted}; upload it first. Machines:\n{names}"
    )


def _ids(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value] if isinstance(value, list) else []


def _statement(item: Record) -> str:
    properties: JsonValue = item.get(PROPERTIES_KEY)
    statement: JsonValue = (
        properties.get(STATEMENT_KEY) if isinstance(properties, dict) else None
    )
    return statement.strip() if isinstance(statement, str) else ""


if __name__ == "__main__":
    sys.exit(main())
