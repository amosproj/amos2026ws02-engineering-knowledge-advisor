from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple

from services.ograg.ontology.names import LITERAL_RANGES, NUMBER_RANGES
from services.search import SearchMode


class EdgeType(StrEnum):
    """Kind of link (``og:edgeType``)."""

    PARENT = "parent"
    """Link to the record's parent. Losing last one marks the record for review."""
    SIMPLE = "simple"
    """Default link."""


@dataclass(frozen=True)
class EnumEntry:
    id: str
    display_name: str
    comment: str = ""


class _DefaultSearchModes(NamedTuple):
    number: SearchMode | None
    literal: SearchMode | None


@dataclass(frozen=True)
class Property:
    """A property inside the ontology.

    Attributes:
        name: property name.
        domain: class the property resides in.
        range: class (nested node, or link), or literal type.
        identity: whether values of this property name the record and are copied into the facts of records whose parent links point to it or to one of its children.
        edge: kind of link set by ``og:edgeType``, ``None`` if not set (a link is then ``simple``).
        search: ``None`` is parsed by range: ``FILTER`` for numbers, ``SEMANTIC`` for other literals, none for class ranges.
        provenance: source document's id.
        allowed: allowed property values.
        delete_with_parent: parent link whose target's deletion deletes the record too.
        max_per_parent: most records of the domain class a parent may have through this parent link, ``None`` for any.
        display_name: name shown to users.
        comment: description shown to users.
    """

    name: str
    domain: str
    range: str
    identity: bool = False
    edge: EdgeType | None = None
    search: tuple[SearchMode, ...] | None = None
    provenance: bool = False
    allowed: tuple[str | EnumEntry, ...] = ()
    multi_value: bool = False
    required: bool = False
    delete_with_parent: bool = False
    max_per_parent: int | None = None
    display_name: str = ""
    comment: str = ""

    @property
    def allowed_ids(self) -> tuple[str, ...]:
        return tuple(v if isinstance(v, str) else v.id for v in self.allowed)

    @property
    def is_parent_link(self) -> bool:
        """Link to the record's parent, losing last one marks the record for review."""
        return self.edge is EdgeType.PARENT

    def __post_init__(self) -> None:
        """Sets the default search modes by range when none are given."""
        if self.search is None:
            modes = self._get_default_search_modes()
            object.__setattr__(
                self, "search", tuple(mode for mode in modes if mode is not None)
            )

    def _get_default_search_modes(self) -> _DefaultSearchModes:
        if self.range in NUMBER_RANGES:
            return _DefaultSearchModes(SearchMode.FILTER, None)
        if self.range in LITERAL_RANGES:
            return _DefaultSearchModes(None, SearchMode.SEMANTIC)
        return _DefaultSearchModes(None, None)
