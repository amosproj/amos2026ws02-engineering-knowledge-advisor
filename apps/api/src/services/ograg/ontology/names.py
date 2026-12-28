"""
Class annotations:
- ``og:record``: stored as records
- ``og:extractable``: whether the document import extracts records of this class (none marked => none extracted)
- ``og:file``: records of this class represent an uploaded file
- ``og:guideline``: every record of this class takes the guideline lane

Property annotations:
- ``og:required``: at least one value must remain after validation
- ``og:multiValue``: values must be supplied as a list
- ``og:identity``: copied as context into facts of records that link to it, only if it has ``og:search``
- ``og:edgeType``: ``parent`` (link to record's parent, losing last one marks record for review) or ``simple`` (default)
- ``og:deleteWithParent``: whether deleting parent deletes the record too (``parent`` edge)
- ``og:maxPerParent``: most records of the class one parent may have through this link (``parent`` edge)
- ``og:search``: ``semantic``, ``lexical`` or ``filter``: text default is ``semantic``, numbers work only with ``filter``
- ``og:provenance``: filled with source document id of a record

A property whose range is a record class is a *link*. Records then store the target id.
A property item may list several classes as its ``domain``, it then defines the property for each of them.

``ClassName`` and ``PropertyName`` name the classes and properties of the ontology file the code needs by role.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from services import JsonValue

NUMBER_RANGES: set[str] = {"Number"}
LITERAL_RANGES: set[str] = {"Text", "URL", "Date", "DateTime"} | NUMBER_RANGES

# JSON-LD keys of a node and kinds of graph items
KEYWORD_PREFIX: str = "@"
JSONLD_TYPE: str = "@type"
JSONLD_ID: str = "@id"
JSONLD_GRAPH: str = "@graph"
CLASS: str = "Class"
PROPERTY: str = "Property"
# keys of a property definition (``@context`` in ontology)
DOMAIN: str = "domain"
RANGE: str = "range"
# keys of classes and properties
DISPLAY_NAME: str = "displayName"
COMMENT: str = "comment"

# class annotations
OG_RECORD: str = "og:record"
OG_EXTRACTABLE: str = "og:extractable"
OG_FILE: str = "og:file"
OG_GUIDELINE: str = "og:guideline"
CLASS_FLAGS: tuple[str, ...] = (
    OG_RECORD,
    OG_EXTRACTABLE,
    OG_FILE,
    OG_GUIDELINE,
)

# property annotations
OG_IDENTITY: str = "og:identity"
OG_EDGE_TYPE: str = "og:edgeType"
# replaced by og:edgeType; refused with a hint so old files don't turn parent links into simple ones
OG_PARENT_LINK: str = "og:parentLink"
OG_DELETE_WITH_PARENT: str = "og:deleteWithParent"
OG_MULTI_VALUE: str = "og:multiValue"
OG_REQUIRED: str = "og:required"
OG_MAX_PER_PARENT: str = "og:maxPerParent"
OG_SEARCH: str = "og:search"
OG_PROVENANCE: str = "og:provenance"
OG_ALLOWED_VALUES: str = "og:allowedValues"
ENUM_ID: str = "id"
ENUM: str = "enum"  # short name for og:allowedValues


class ClassName(StrEnum):
    """Named ontology classes."""

    MACHINE = "Machine"
    ASSEMBLY_GROUP = "AssemblyGroup"
    ASSEMBLY_INSTANCE = "AssemblyInstance"
    KNOWLEDGE_ITEM = "KnowledgeItem"


class PropertyName(StrEnum):
    """Named ontology properties."""

    NAME = "name"
    IDENTIFIER = "identifier"
    DEFINED_IN = "definedIn"
    PROPERTIES = "properties"
    SIZE_X = "sizeX"
    SIZE_Y = "sizeY"
    SIZE_Z = "sizeZ"
    INSTANCE_OF = "instanceOf"
    PART_OF = "partOf"
    ROOT_OF = "rootOf"
    OCCURRENCE_ID = "occurrenceId"
    PATH = "path"
    BUCKETS = "buckets"


def get_local_name(iri: str) -> str:
    """Normalize a name, e.g. ``og:hasConstraint``, ``https://...#hasConstraint`` to ``hasConstraint``."""
    for sep in ("#", "/", ":"):
        if sep in iri:
            iri = iri.rsplit(sep, maxsplit=1)[1]
    return iri


def get_link_target_id(value: JsonValue) -> JsonValue:
    """Returns target id a link ``value`` holds: ``value["@id"]`` if ``value`` is a dict, else ``value``."""
    return value.get(JSONLD_ID) if isinstance(value, dict) else value


def to_list[T](value: T | list[T]) -> list[T]:
    """Returns list-wrapped ``value``, or ``value`` if already a list."""
    return value if isinstance(value, list) else [value]


def get_type(node: Mapping[str, JsonValue], default: str = "") -> str:
    """Returns the type of ``node`` if set, otherwise ``default``."""
    return get_local_name(str(node.get(JSONLD_TYPE, default)))
