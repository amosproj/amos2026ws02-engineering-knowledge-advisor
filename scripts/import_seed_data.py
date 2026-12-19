"""Import knowledge items (JSON Lines) onto a machine: an uploaded one, or a new one from a STEP file.


See ``apps/api/README.md``, section "Seed knowledge".

Usage:
    uv run --project apps/api python scripts/import_seed_data.py records.jsonl --machine <identifier or name> [--dry-run]
    uv run --project apps/api python scripts/import_seed_data.py records.jsonl --step-file machine.stp [--machine <name>] [--force-create] [--dry-run]
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_API_URL: str = "http://localhost:8080/api"  # Docker Compose, via the web proxy
RECORDS_PATH: str = "/v1/records"
TIMEOUT_SECONDS: int = 30
# STEP upload, as the app does it: same format and the same processing time limit
CAD_FILE_CLASS: str = "CadFile"
CAD_FILE_FORMAT: str = "STEP"
PART_OF_LINK: str = "partOf"
UPLOAD_STATUS_INCLUDE: str = "status,upload"
UPLOAD_FILE_FIELD: str = "file"
READY: str = "ready"
FAILED: str = "failed"
POLL_SECONDS: int = 2
MAX_PROCESSING_SECONDS: int = 15 * 60
COMPLETE_ATTEMPTS: int = 3
PRIVATE_DIR: Path = Path(__file__).resolve().parents[1] / "private"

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
AUTHOR_KEY: str = "author"
# the script maps these itself, any other field is sent as is and the API drops the unknown ones
MAPPED_FIELDS: tuple[str, ...] = (ITEM_ID_KEY, AUTHOR_KEY, GROUP_LINK, MACHINE_LINK)

# same shape as services.json_types in apps/api, without its pydantic dependency
type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)
type Record = dict[str, JsonValue]


class SeedError(Exception):
    """An item, or the machine, cannot be used."""


class MachineNotFound(SeedError):
    """No machine has the identifier or name."""


def _resolve_step_file(step_file: Path) -> Path:
    """Returns the STEP file only if it resolves to a regular file under ``private/``."""
    try:
        private_dir: Path = PRIVATE_DIR.resolve(strict=True)
        resolved: Path = step_file.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise SeedError(f"could not resolve STEP file under {PRIVATE_DIR}") from error
    try:
        resolved.relative_to(private_dir)
    except ValueError as error:
        raise SeedError(f"STEP file must resolve inside {PRIVATE_DIR}") from error
    if not resolved.is_file():
        raise SeedError(f"no STEP file at {step_file}")
    return resolved


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url: str = base_url.rstrip("/")

    def records(self, **params: str) -> list[Record]:
        query: str = urllib.parse.urlencode(params)
        found: JsonValue = self._send("GET", f"{RECORDS_PATH}?{query}")
        if not isinstance(found, list):
            raise SeedError(f"GET {RECORDS_PATH} returned no list")
        return [r for r in found if isinstance(r, dict)]

    def post(self, record: Record, path: str = RECORDS_PATH) -> Record:
        written: JsonValue = self._send("POST", path, record)
        if not isinstance(written, dict):
            raise SeedError(f"unexpected response {written!r}")
        return written

    def get(self, path: str) -> Record:
        found: JsonValue = self._send("GET", path)
        if not isinstance(found, dict):
            raise SeedError(f"unexpected response {found!r}")
        return found

    def upload_step(self, step_file: Path, machine_name: str) -> str:
        """Creates the machine and its CAD file, uploads the STEP file and waits until it is processed.

        Returns:
            id of the new machine.
        """
        step_file = _resolve_step_file(step_file)
        machine_id: str = _written_id(
            self.post({TYPE_KEY: MACHINE_CLASS, NAME_KEY: machine_name})
        )
        modified: datetime = datetime.fromtimestamp(step_file.stat().st_mtime, UTC)
        cad_file: Record = {
            TYPE_KEY: CAD_FILE_CLASS,
            NAME_KEY: step_file.name,
            "format": CAD_FILE_FORMAT,
            "timestamp": modified.isoformat(),
            PART_OF_LINK: machine_id,
        }
        cad_file_id: str = _written_id(self.post(cad_file))
        content: bytes = step_file.read_bytes()
        form: Record = self.post(
            {"size": len(content)}, f"{RECORDS_PATH}/{cad_file_id}/upload-form"
        )
        url: JsonValue = form.get("url")
        fields: JsonValue = form.get("fields")
        if not isinstance(url, str) or not isinstance(fields, dict):
            raise SeedError(f"unexpected upload form {form!r}")
        print(f"uploading {step_file.name} ({len(content)} bytes)")
        self._upload_to_storage(
            urllib.parse.urljoin(self.base_url + "/", url),
            {key: str(value) for key, value in fields.items()},
            step_file.name,
            content,
        )
        status: str = self._complete(cad_file_id)
        print(f"processing {step_file.name}, this can take a few minutes")
        deadline: float = time.monotonic() + MAX_PROCESSING_SECONDS
        view: Record = {}
        while status not in (READY, FAILED):
            if time.monotonic() > deadline:
                raise SeedError(
                    f"{step_file.name} is still processing after {MAX_PROCESSING_SECONDS} s"
                )
            time.sleep(POLL_SECONDS)
            view = self.get(
                f"{RECORDS_PATH}/{cad_file_id}?include={UPLOAD_STATUS_INCLUDE}"
            )
            upload: JsonValue = view.get("upload")
            status = str(upload.get("status")) if isinstance(upload, dict) else FAILED
        if status == FAILED:
            raise SeedError(
                f"processing {step_file.name} failed: {view.get('upload')!r}"
            )
        print(f"created machine {machine_name} from {step_file.name}")
        return machine_id

    def _complete(self, cad_file_id: str) -> str:
        """Confirms the upload, retried while the worker holds the file. Returns the upload status."""
        path: str = f"{RECORDS_PATH}/{cad_file_id}/complete"
        for attempt in range(1, COMPLETE_ATTEMPTS + 1):
            try:
                return str(self.post({}, path).get("status"))
            except SeedError:
                if attempt == COMPLETE_ATTEMPTS:
                    raise
                time.sleep(attempt)
        raise AssertionError("unreachable")

    def _upload_to_storage(
        self, url: str, fields: dict[str, str], file_name: str, content: bytes
    ) -> None:
        """Posts the file to the presigned storage form, as multipart/form-data."""
        boundary: str = uuid.uuid4().hex
        parts: list[bytes] = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key, value in fields.items()
        ]
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{UPLOAD_FILE_FIELD}"; '
            f'filename="{file_name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        request = urllib.request.Request(
            url,
            data=b"".join(parts),
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):
                pass
        except urllib.error.HTTPError as error:
            raise SeedError(
                f"storage refused the upload: {error.code} {error.read().decode()}"
            ) from error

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

    def __init__(self, api: Api, machine_id: str) -> None:
        self.id: str = machine_id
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

    def to_record(
        self, item: Record, editor_name: str = "", editor_email: str = ""
    ) -> Record:
        """The ``KnowledgeItem`` body for ``POST /records``."""
        if not _statement(item):
            raise SeedError("has no statement")
        record: Record = {
            key: value for key, value in item.items() if key not in MAPPED_FIELDS
        }
        record[TYPE_KEY] = KNOWLEDGE_CLASS
        author: JsonValue = item.get(AUTHOR_KEY)
        if isinstance(author, str) and author.strip():
            record["editorName"] = author.strip()
        elif editor_name:
            record["editorName"] = editor_name
            if editor_email:
                record["editorEmail"] = editor_email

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
        description="Import knowledge items onto an uploaded machine, or a new one from a STEP file."
    )
    parser.add_argument(
        "records", type=Path, help="knowledge items, one JSON object per line"
    )
    parser.add_argument(
        "--machine",
        help="identifier or name of the uploaded machine; without it, the machines are listed. "
        "With --step-file: name of the new machine (default: the file name)",
    )
    parser.add_argument(
        "--step-file",
        type=Path,
        help="STEP file of the machine: uploaded and processed before the import, "
        "unless a machine of that name exists",
    )
    parser.add_argument(
        "--force-create",
        action="store_true",
        help="with --step-file: upload a new machine even if one of that name exists",
    )
    parser.add_argument(
        "--editor-name",
        default="",
        help="last editor of the items without an author",
    )
    parser.add_argument(
        "--editor-email",
        default="",
        help="with --editor-name: email of that editor",
    )
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="API base URL")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be imported, post no knowledge items (--step-file still uploads the machine)",
    )
    args: argparse.Namespace = parser.parse_args(argv)

    editor_name: str = args.editor_name.strip()
    editor_email: str = args.editor_email.strip()
    if editor_email and not editor_name:
        parser.error("--editor-email needs --editor-name")

    api = Api(args.api_url)
    step_file: Path | None = args.step_file
    machine_name: str = args.machine or (step_file.name if step_file else "")
    try:
        lines: list[str] = args.records.read_text(encoding="utf-8").splitlines()
        if step_file is not None and not step_file.is_file():
            raise SeedError(f"no STEP file at {step_file}")
        # also in a dry run: the items are checked against the new machine's assembly groups
        machine_id: str = (
            _machine_for_step(api, step_file, machine_name, args.force_create)
            if step_file is not None
            else _find_machine(api, args.machine)
        )
        machine = Machine(api, machine_id)
        existing: set[str] = machine.statements(api)
    except (OSError, SeedError) as error:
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
                targets.append(f"machine {machine_name}")
            if statement in existing:
                print(
                    f"skipped {label} -> {', '.join(targets)}: already on the machine: {statement}"
                )
                counts["skipped"] += 1
                continue
            record: Record = machine.to_record(item, editor_name, editor_email)
            if not args.dry_run:
                written: Record = api.post(record)
                for warning in _ids(written.get(WARNINGS_KEY)):
                    print(f"warning {label}: {warning}")
            print(f"{verb} {label} -> {', '.join(targets)}: {statement}")
            existing.add(statement)
            counts[verb] += 1
        except (json.JSONDecodeError, OSError, SeedError) as error:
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
    raise MachineNotFound(
        f"no machine has the identifier or name {wanted}; upload it first. Machines:\n{names}"
    )


def _machine_for_step(api: Api, step_file: Path, name: str, force_create: bool) -> str:
    """Id of the machine named ``name``; uploaded from ``step_file`` if there is none, or always with ``force_create``."""
    if not force_create:
        try:
            machine_id: str = _find_machine(api, name)
        except MachineNotFound:
            pass
        else:
            print(
                f"machine {name} exists, {step_file.name} is not uploaded again (--force-create uploads a new one)"
            )
            return machine_id
    return api.upload_step(step_file, name)


def _written_id(written: Record) -> str:
    written_id: JsonValue = written.get(ITEM_ID_KEY)
    if not isinstance(written_id, str):
        raise SeedError(f"unexpected response {written!r}")
    return written_id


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
