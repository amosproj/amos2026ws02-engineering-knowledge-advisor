from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from services import JsonObject, JsonValue, SearchMode
from services.ograg.ontology.description import ClassLabel
from services.ograg.ontology.names import (
    CLASS,
    CLASS_FLAGS,
    COMMENT,
    DISPLAY_NAME,
    DOMAIN,
    ENUM,
    ENUM_ID,
    JSONLD_GRAPH,
    JSONLD_ID,
    JSONLD_TYPE,
    LITERAL_RANGES,
    NUMBER_RANGES,
    OG_ALLOWED_VALUES,
    OG_ANCHOR,
    OG_DELETE_WITH_PARENT,
    OG_EDGE_TYPE,
    OG_EXTRACTABLE,
    OG_FILE,
    OG_GUIDELINE,
    OG_IDENTITY,
    OG_MAX_PER_PARENT,
    OG_MULTI_VALUE,
    OG_PARENT_LINK,
    OG_PROVENANCE,
    OG_RECORD,
    OG_REQUIRED,
    OG_SEARCH,
    PROPERTY,
    RANGE,
    get_local_name,
)
from services.ograg.ontology.property import EdgeType, EnumEntry, Property

MODE_NAMES: set[str] = {mode.value for mode in SearchMode}
VERSION_LENGTH: int = 12
EDGE_TYPE_NAMES: set[str] = {edge.value for edge in EdgeType}

PROPERTY_NAME_PATTERN: str = "{domain}.{name}"

ERROR_CONFLICTING_ENUM_KEYS: str = (
    f"{{key}} defines both {ENUM} and {OG_ALLOWED_VALUES}"
)
ERROR_BLANK_ENUM_ENTRY: str = (
    f"{{key}} enum requires nonblank {ENUM_ID} and {DISPLAY_NAME}"
)
ERROR_INVALID_ENUM_ENTRY: str = "{key} enum needs either nonblank strings or objects"
ERROR_DUPLICATE_ENUM_ID: str = "{key} enum has duplicate id {identifier!r}"
ERROR_ENUM_NOT_LITERAL: str = "{domain}.{name} enum requires a literal range"
ERROR_FLAG_NOT_BOOLEAN: str = "{domain}.{name} requires a boolean for {key}"
ERROR_UNKNOWN_SEARCH_MODES: str = (
    "property {domain}.{name} has unknown search modes {modes}"
)
ERROR_SEARCH_MODES_NOT_TEXTS: str = f"property {{domain}}.{{name}} needs a list of texts in {OG_SEARCH!r}, found {{found!r}}"
ERROR_ALLOWED_VALUES_NOT_LIST: str = f"property {{domain}}.{{name}} needs a non-empty list in {OG_ALLOWED_VALUES!r} or {ENUM!r}, found {{found!r}}"
ERROR_DOCUMENT_NOT_OBJECT: str = "ontology file must hold a JSON object"
ERROR_GRAPH_NOT_OBJECTS: str = f"ontology needs {JSONLD_GRAPH!r} as a list of objects"
ERROR_ANCHOR_COUNT: str = f'ontology must mark exactly one class with "{OG_ANCHOR}": true, found {{anchor_classes}}'
ERROR_ANCHOR_NOT_RECORD: str = (
    f'anchor class {{anchor_cls!r}} must be a record class ("{OG_RECORD}": true)'
)
ERROR_EXTRACTABLE_NOT_RECORD: str = (
    f'extractable classes must be record classes ("{OG_RECORD}": true): {{classes}}'
)
ERROR_FILE_NOT_RECORD: str = (
    f'file classes must be record classes ("{OG_RECORD}": true): {{classes}}'
)
ERROR_DELETE_WITH_PARENT_NOT_PARENT_EDGE: str = f"{OG_DELETE_WITH_PARENT!r} on {{domain}}.{{name}}, which is not a {EdgeType.PARENT.value!r} edge"
ERROR_MAX_PER_PARENT_NOT_PARENT_EDGE: str = f"{OG_MAX_PER_PARENT!r} on {{domain}}.{{name}}, which is not a {EdgeType.PARENT.value!r} edge"
ERROR_MAX_PER_PARENT_NOT_POSITIVE: str = f"property {{domain}}.{{name}} needs a positive integer in {OG_MAX_PER_PARENT!r}, found {{found!r}}"
ERROR_LABEL_NOT_TEXT: str = "{name!r} needs a text in {key!r}, found {found!r}"
ERROR_ITEM_WITHOUT_KEY: str = "ontology item has no {key!r}: {item}"
ERROR_PROPERTY_WITHOUT_KEY: str = "property {name!r} has no {key!r}"
ERROR_UNKNOWN_DOMAIN: str = "property {name!r} has an unknown domain"
ERROR_UNKNOWN_RANGE: str = "property {name!r} has an unknown range"
ERROR_EDGE_TYPE_NOT_LINK: str = (
    f"{OG_EDGE_TYPE!r} on {{domain}}.{{name}}, which is not a link to a record class"
)
ERROR_UNKNOWN_EDGE_TYPE: str = f"property {{domain}}.{{name}} has an unknown {OG_EDGE_TYPE!r} {{found!r}}, expected one of {{edge_types}}"
ERROR_PARENT_LINK_REPLACED: str = f"property {{domain}}.{{name}} uses {OG_PARENT_LINK!r}, which is replaced by {OG_EDGE_TYPE!r}: {EdgeType.PARENT.value!r}"
ERROR_PARENT_EDGE_CYCLE: str = f"{EdgeType.PARENT.value!r} edges between classes must not be cyclic: {{cycle_classes}}"
ERROR_DUPLICATE_PROPERTY: str = "property {domain}.{name} is defined twice"
ERROR_DOMAIN_NOT_NAMES: str = (
    "property {name!r} needs a class or a list of classes as domain, found {found!r}"
)
ERROR_GUIDELINE_NOT_RECORD: str = (
    f"classes marked {OG_GUIDELINE!r} must be record classes, found {{classes}}"
)
ERROR_GUIDELINE_ON_ANCHOR: str = (
    f"the anchor class {{cls!r}} cannot be marked {OG_GUIDELINE!r}"
)


class OntologyError(ValueError):
    """Ontology is malformed and cannot be loaded."""


def read_document(path: str | Path) -> JsonObject:
    """Returns the parsed ontology file at ``path``.

    Raises:
        OSError: file cannot be read.
        json.JSONDecodeError: file is not JSON.
        OntologyError: file holds no JSON object.
    """
    document: JsonValue = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(document, dict):
        raise OntologyError(ERROR_DOCUMENT_NOT_OBJECT)
    return document


def parse_document(document: Mapping[str, JsonValue]) -> Declarations:
    """Returns the checked declarations of ``document``, a parsed JSON-LD ontology.

    Raises:
        OntologyError: ontology is malformed (see ``Ontology.from_jsonld``).
    """
    declared = Declarations()
    for item in _get_graph_items(document):
        declared.read(item)
    declared.validate()
    return declared


def get_version(document: Mapping[str, JsonValue]) -> str:
    """Returns content hash of ``document``. Equal documents have equal versions."""
    data: bytes = json.dumps(document, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()[:VERSION_LENGTH]


def _get_graph_items(document: Mapping[str, JsonValue]) -> list[JsonObject]:
    """Returns items of ontology's ``@graph``.

    Raises:
        OntologyError: ``@graph`` is missing, or not a list of objects.
    """
    graph: JsonValue = document.get(JSONLD_GRAPH)
    if not isinstance(graph, list):
        raise OntologyError(ERROR_GRAPH_NOT_OBJECTS)
    items: list[JsonObject] = [item for item in graph if isinstance(item, dict)]
    if len(items) != len(graph):
        raise OntologyError(ERROR_GRAPH_NOT_OBJECTS)
    return items


def _get_texts(value: JsonValue) -> list[str] | None:
    """Returns ``value`` if it is a list of strings, else ``None``."""
    if not isinstance(value, list):
        return None
    strings: list[str] = [val for val in value if isinstance(val, str)]
    return strings if len(strings) == len(value) else None


def _parse_enum(
    item: Mapping[str, JsonValue], domain: str, name: str, range_name: str
) -> tuple[str | EnumEntry, ...]:
    if ENUM not in item and OG_ALLOWED_VALUES not in item:
        return ()
    key: str = PROPERTY_NAME_PATTERN.format(domain=domain, name=name)
    if ENUM in item and OG_ALLOWED_VALUES in item:
        raise OntologyError(ERROR_CONFLICTING_ENUM_KEYS.format(key=key))
    values: JsonValue = item.get(ENUM, item.get(OG_ALLOWED_VALUES))
    if not isinstance(values, list) or not values:
        raise OntologyError(
            ERROR_ALLOWED_VALUES_NOT_LIST.format(domain=domain, name=name, found=values)
        )

    enriched: bool = isinstance(values[0], dict)
    entries: list[str | EnumEntry] = []
    seen: set[str] = set()
    for value in values:
        if range_name in NUMBER_RANGES and type(value) in (int, float):
            value = str(value)
        identifier: str
        if enriched and isinstance(value, dict):
            identifier = _get_label(value, key, ENUM_ID).strip()
            label: str = _get_label(value, key, DISPLAY_NAME).strip()
            if not identifier or not label:
                raise OntologyError(ERROR_BLANK_ENUM_ENTRY.format(key=key))
            entries.append(
                EnumEntry(identifier, label, _get_label(value, key, COMMENT))
            )
        elif not enriched and isinstance(value, str) and value.strip():
            entries.append(value.strip())
            identifier = value.strip().casefold()
        else:
            raise OntologyError(ERROR_INVALID_ENUM_ENTRY.format(key=key))
        if identifier in seen:
            raise OntologyError(
                ERROR_DUPLICATE_ENUM_ID.format(key=key, identifier=identifier)
            )
        seen.add(identifier)
    return tuple(entries)


def _get_required_name(item: Mapping[str, JsonValue], key: str, missing: str) -> str:
    """Returns local name of ``item[key]``.

    Args:
        item: item of the ontology ``@graph``.
        key: ``item`` must have this key.
        missing: error if it doesn't.

    Raises:
        OntologyError: ``item`` has no ``key``.
    """
    if key not in item:
        raise OntologyError(missing)
    return get_local_name(str(item[key]))


def _get_domains(name: str, item: Mapping[str, JsonValue]) -> list[str]:
    """Returns the local names of the classes in ``item``'s domain: one class or a list of classes.

    Raises:
        OntologyError: ``item`` has no domain, or it is neither a text nor a non-empty list of texts.
    """
    if DOMAIN not in item:
        raise OntologyError(ERROR_PROPERTY_WITHOUT_KEY.format(name=name, key=DOMAIN))
    domain: JsonValue = item[DOMAIN]
    names: list[str] | None = (
        [domain] if isinstance(domain, str) else _get_texts(domain)
    )
    if not names:
        raise OntologyError(ERROR_DOMAIN_NOT_NAMES.format(name=name, found=domain))
    return [get_local_name(cls) for cls in names]


def _get_label(item: Mapping[str, JsonValue], name: str, key: str) -> str:
    """Returns the text ``item[key]``, or ``""`` if ``item`` has no ``key``.

    Args:
        item: class or property item of the ontology ``@graph``.
        name: local name of ``item``, for the error.
        key: ``DISPLAY_NAME`` or ``COMMENT``.

    Raises:
        OntologyError: ``item[key]`` is not a text.
    """
    value: JsonValue = item.get(key, "")
    if not isinstance(value, str):
        raise OntologyError(
            ERROR_LABEL_NOT_TEXT.format(name=name, key=key, found=value)
        )
    return value


def _find_parent_cycle(
    cls_path: list[str], parent_classes: Mapping[str, list[str]]
) -> list[str] | None:
    """Returns a path of parent classes from ``cls_path[-1]`` back to ``cls_path[0]``, or ``None`` if there are none.

    Args:
        cls_path: classes walked so far, starting at the class to check.
        parent_classes: class -> classes its parent links point to.
    """
    for parent_cls in parent_classes.get(cls_path[-1], []):
        if parent_cls == cls_path[0]:
            return [*cls_path, parent_cls]
        if parent_cls not in cls_path:
            cycle_classes: list[str] | None = _find_parent_cycle(
                [*cls_path, parent_cls], parent_classes
            )
            if cycle_classes is not None:
                return cycle_classes
    return None


@dataclass
class Declarations:
    """Helper to parse JSON-LD ontology."""

    classes: set[str] = field(default_factory=set)
    properties: dict[tuple[str, str], Property] = field(default_factory=dict)
    flags: dict[str, list[str]] = field(
        default_factory=lambda: {flag: [] for flag in CLASS_FLAGS}
    )
    class_labels: dict[str, ClassLabel] = field(default_factory=dict)

    @property
    def anchor_classes(self) -> list[str]:
        return self.flags[OG_ANCHOR]

    @property
    def record_classes(self) -> list[str]:
        return self.flags[OG_RECORD]

    @property
    def extractable_classes(self) -> list[str]:
        return self.flags[OG_EXTRACTABLE]

    @property
    def file_classes(self) -> list[str]:
        return self.flags[OG_FILE]

    @property
    def guideline_classes(self) -> list[str]:
        return self.flags[OG_GUIDELINE]

    def read(self, item: Mapping[str, JsonValue]) -> None:
        """Parses ``item``, one class or property item of the ontology ``@graph``.

        Raises:
            OntologyError:
                - ``item`` has no ``@id`` or ``@type``
                - property has no ``domain`` or ``range``
                - unknown ``SearchMode``
                - or an annotation's value has a wrong type
        """
        missing: str = ERROR_ITEM_WITHOUT_KEY
        name: str = _get_required_name(
            item, JSONLD_ID, missing.format(key=JSONLD_ID, item=item)
        )
        kind: str = _get_required_name(
            item, JSONLD_TYPE, missing.format(key=JSONLD_TYPE, item=item)
        )
        if kind == CLASS:
            self._parse_class(name, item)
        elif kind == PROPERTY:
            self._parse_property(name, item)

    def _parse_class(self, name: str, item: Mapping[str, JsonValue]) -> None:
        self.classes.add(name)
        self.class_labels[name] = ClassLabel(
            display_name=_get_label(item, name, DISPLAY_NAME),
            comment=_get_label(item, name, COMMENT),
        )
        for flag, flagged in self.flags.items():
            if item.get(flag) is True:
                flagged.append(name)

    def _parse_property(self, name: str, item: Mapping[str, JsonValue]) -> None:
        """Adds the property ``name`` to each class of ``item``'s domain."""
        for domain in _get_domains(name, item):
            self._parse_property_of(domain, name, item)

    def _parse_property_of(
        self, domain: str, name: str, item: Mapping[str, JsonValue]
    ) -> None:
        range_name: str = _get_required_name(
            item, RANGE, ERROR_PROPERTY_WITHOUT_KEY.format(name=name, key=RANGE)
        )
        search: JsonValue = item.get(OG_SEARCH)

        def get_as_flag(key: str) -> bool:
            value: JsonValue = item.get(key, False)
            if not isinstance(value, bool):
                raise OntologyError(
                    ERROR_FLAG_NOT_BOOLEAN.format(domain=domain, name=name, key=key)
                )
            return value

        prop: Property = Property(
            name=name,
            domain=domain,
            range=range_name,
            identity=item.get(OG_IDENTITY) is True,
            edge=self._parse_edge_type(domain, name, item),
            search=None
            if search is None
            else self._parse_search_modes(domain, name, search),
            provenance=item.get(OG_PROVENANCE) is True,
            allowed=_parse_enum(item, domain, name, range_name),
            multi_value=get_as_flag(OG_MULTI_VALUE),
            required=get_as_flag(OG_REQUIRED),
            delete_with_parent=item.get(OG_DELETE_WITH_PARENT) is True,
            max_per_parent=self._parse_max_per_parent(domain, name, item),
            display_name=_get_label(item, name, DISPLAY_NAME),
            comment=_get_label(item, name, COMMENT),
        )
        if (prop.domain, prop.name) in self.properties:
            raise OntologyError(
                ERROR_DUPLICATE_PROPERTY.format(domain=prop.domain, name=prop.name)
            )
        self.properties[(prop.domain, prop.name)] = prop

    def _parse_edge_type(
        self, domain: str, name: str, item: Mapping[str, JsonValue]
    ) -> EdgeType | None:
        """
        Raises:
            OntologyError: ``item`` still uses ``og:parentLink``, or names an unknown edge type.
        """
        if OG_PARENT_LINK in item:
            raise OntologyError(
                ERROR_PARENT_LINK_REPLACED.format(domain=domain, name=name)
            )
        found: JsonValue = item.get(OG_EDGE_TYPE)
        if found is None:
            return None
        if not isinstance(found, str) or found not in EDGE_TYPE_NAMES:
            raise OntologyError(
                ERROR_UNKNOWN_EDGE_TYPE.format(
                    domain=domain,
                    name=name,
                    found=found,
                    edge_types=sorted(EDGE_TYPE_NAMES),
                )
            )
        return EdgeType(found)

    def _parse_max_per_parent(
        self, domain: str, name: str, item: Mapping[str, JsonValue]
    ) -> int | None:
        """
        Raises:
            OntologyError: ``og:maxPerParent`` is not a positive integer.
        """
        found: JsonValue = item.get(OG_MAX_PER_PARENT)
        if found is None:
            return None
        if isinstance(found, bool) or not isinstance(found, int) or found < 1:
            raise OntologyError(
                ERROR_MAX_PER_PARENT_NOT_POSITIVE.format(
                    domain=domain, name=name, found=found
                )
            )
        return found

    def _parse_search_modes(
        self, domain: str, name: str, modes: JsonValue
    ) -> tuple[SearchMode, ...]:
        texts: list[str] | None = _get_texts(modes)
        if texts is None:
            raise OntologyError(
                ERROR_SEARCH_MODES_NOT_TEXTS.format(
                    domain=domain, name=name, found=modes
                )
            )
        unknown: set[str] = set(texts) - MODE_NAMES
        if unknown:
            raise OntologyError(
                ERROR_UNKNOWN_SEARCH_MODES.format(
                    domain=domain, name=name, modes=unknown
                )
            )
        return tuple(map(SearchMode, texts))

    def validate(self) -> None:
        """Raises ``OntologyError`` for invalid declarations."""
        self._validate_anchor()
        self._validate_extractable_classes()
        self._validate_file_classes()
        self._validate_guideline_classes()
        self._validate_properties()
        self._validate_parent_links()

    def _validate_parent_links(self) -> None:
        """
        Raises:
            OntologyError: parent links lead back to their class through other classes. The record service checks
                for loops within one class only: a parent link to the own class (a tree, e.g. groups in groups) is
                allowed, and a record that would become its own ancestor is refused.
        """
        parent_classes: dict[str, list[str]] = {}
        for prop in self.properties.values():
            if prop.is_parent_link and prop.range != prop.domain:
                parent_classes.setdefault(prop.domain, []).append(prop.range)
        for cls in parent_classes:
            cycle_classes: list[str] | None = _find_parent_cycle([cls], parent_classes)
            if cycle_classes is not None:
                raise OntologyError(
                    ERROR_PARENT_EDGE_CYCLE.format(
                        cycle_classes=" -> ".join(cycle_classes)
                    )
                )

    def _validate_anchor(self) -> None:
        # only one anchor class allowed
        if len(self.anchor_classes) != 1:
            raise OntologyError(
                ERROR_ANCHOR_COUNT.format(anchor_classes=self.anchor_classes)
            )

        # anchors must be records
        if self.anchor_classes[0] not in self.record_classes:
            raise OntologyError(
                ERROR_ANCHOR_NOT_RECORD.format(anchor_cls=self.anchor_classes[0])
            )

    def _validate_extractable_classes(self) -> None:
        # extractable classes must be records
        non_record_classes: list[str] = [
            cls for cls in self.extractable_classes if cls not in self.record_classes
        ]
        if non_record_classes:
            raise OntologyError(
                ERROR_EXTRACTABLE_NOT_RECORD.format(classes=non_record_classes)
            )

    def _validate_file_classes(self) -> None:
        # file classes must be records
        non_record_classes: list[str] = [
            cls for cls in self.file_classes if cls not in self.record_classes
        ]
        if non_record_classes:
            raise OntologyError(
                ERROR_FILE_NOT_RECORD.format(classes=non_record_classes)
            )

    def _validate_guideline_classes(self) -> None:
        non_record_classes: list[str] = [
            cls for cls in self.guideline_classes if cls not in self.record_classes
        ]
        if non_record_classes:
            raise OntologyError(
                ERROR_GUIDELINE_NOT_RECORD.format(classes=non_record_classes)
            )
        for cls in self.guideline_classes:
            # the anchor groups the facts that answer, guidelines are checked after the answer
            if cls in self.anchor_classes:
                raise OntologyError(ERROR_GUIDELINE_ON_ANCHOR.format(cls=cls))

    def _validate_properties(self) -> None:
        for prop in self.properties.values():
            # domain has to be known class
            if prop.domain not in self.classes:
                raise OntologyError(ERROR_UNKNOWN_DOMAIN.format(name=prop.name))

            # literal ranges must be known
            if prop.range not in self.classes and prop.range not in LITERAL_RANGES:
                raise OntologyError(ERROR_UNKNOWN_RANGE.format(name=prop.name))

            if prop.allowed and prop.range not in LITERAL_RANGES:
                raise OntologyError(
                    ERROR_ENUM_NOT_LITERAL.format(domain=prop.domain, name=prop.name)
                )

            # only links have an edge type
            if prop.edge is not None and prop.range not in self.record_classes:
                raise OntologyError(
                    ERROR_EDGE_TYPE_NOT_LINK.format(domain=prop.domain, name=prop.name)
                )

            # only parent links can delete their record with the parent
            if prop.delete_with_parent and not prop.is_parent_link:
                raise OntologyError(
                    ERROR_DELETE_WITH_PARENT_NOT_PARENT_EDGE.format(
                        domain=prop.domain, name=prop.name
                    )
                )

            # only parent links limit the records of a parent
            if prop.max_per_parent is not None and not prop.is_parent_link:
                raise OntologyError(
                    ERROR_MAX_PER_PARENT_NOT_PARENT_EDGE.format(
                        domain=prop.domain, name=prop.name
                    )
                )
