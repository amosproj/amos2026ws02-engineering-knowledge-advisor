from __future__ import annotations

import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

from services import JsonObject, JsonValue
from services.ograg.ontology.names import (
    JSONLD_ID,
    JSONLD_TYPE,
    KEYWORD_PREFIX,
    NUMBER_RANGES,
    get_link_target_id,
    get_local_name,
    get_type,
    to_list,
)
from services.ograg.ontology.property import EnumEntry, Property

if TYPE_CHECKING:  # at runtime it would be circular: model imports this module
    from services.ograg.ontology.model import Ontology

DROPPED_VALUE_SHOWN_LENGTH: int = 60

ERROR_INVALID_VALUE: str = "{domain}.{name} {shown!r}: {reason}"
ERROR_LIST_REQUIRED: str = "{domain}.{name} requires a list"
ERROR_SINGLE_VALUE_REQUIRED: str = "{domain}.{name} requires a single value"
ERROR_MISSING_REQUIRED_PROPERTY: str = "{domain}.{name} is required"
ERROR_NOT_ALLOWED: str = "not one of {allowed}"
ERROR_NOT_A_NUMBER: str = "not a number"
WARNING_DROPPED_NODE: str = "dropped node of type {node_type!r}"
WARNING_DROPPED_PROPERTY: str = "dropped unknown property {node_type}.{key}"
WARNING_DROPPED_LINK: str = "dropped link of {domain}.{name} without an id"
WARNING_DROPPED_NON_OBJECT: str = "dropped non-object value of {domain}.{name}"
WARNING_DROPPED_STRUCTURED: str = "dropped structured value of {domain}.{name}"
WARNING_DROPPED_VALUE: str = "dropped {domain}.{name} {shown!r}: {reason}"


class RecordError(ValueError):
    """The record cannot be stored."""


def validate_node(
    ontology: Ontology, node: Mapping[str, JsonValue], expected_type: str | None = None
) -> tuple[JsonObject, list[str]]:
    """Returns cleaned ``node`` validated on ``ontology``, and warnings about drops."""
    return _NodeValidator(ontology).validate(node, expected_type)


def parse_number(text: str) -> int | float | None:
    """Returns ``text`` as a number. ``int`` if no point present, else ``float``. ``None`` if ``text`` is NaN."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number: float = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _get_number(text: str) -> int | float:
    """Returns value of a number property and parses it.

    Raises:
        ValueError: ``text`` is NaN.
    """
    number: int | float | None = parse_number(text)
    if number is None:
        raise ValueError(ERROR_NOT_A_NUMBER)
    return number


def _get_allowed_value(value: JsonValue, prop: Property) -> str:
    if prop.range in NUMBER_RANGES and type(value) in (int, float):
        value = str(value)
    if isinstance(value, str):
        for entry in prop.allowed:
            if isinstance(entry, EnumEntry):
                if value == entry.id:
                    return entry.id
            elif value.strip().casefold() == entry.casefold():
                return entry
    reason: str = ERROR_NOT_ALLOWED.format(allowed=", ".join(prop.allowed_ids))
    raise RecordError(
        ERROR_INVALID_VALUE.format(
            domain=prop.domain,
            name=prop.name,
            shown=str(value)[:DROPPED_VALUE_SHOWN_LENGTH],
            reason=reason,
        )
    )


class _NodeValidator:
    """Validates a node and its nested nodes against an ``ontology``."""

    def __init__(self, ontology: Ontology):
        self.ontology: Ontology = ontology

    def validate(
        self, node: Mapping[str, JsonValue], expected_type: str | None
    ) -> tuple[JsonObject, list[str]]:
        """Returns ``(cleaned node, drops)`` pair."""
        node_type: str = get_type(node, expected_type or "")
        if node_type not in self.ontology.classes or (
            expected_type and node_type != expected_type
        ):
            return {}, [WARNING_DROPPED_NODE.format(node_type=node_type)]

        clean: JsonObject = {JSONLD_TYPE: node_type}
        if JSONLD_ID in node:
            clean[JSONLD_ID] = str(node[JSONLD_ID])

        drops: list[str] = []
        for key, value in node.items():
            if key.startswith(KEYWORD_PREFIX):
                continue

            prop: Property | None = self.ontology.properties.get(
                (node_type, get_local_name(key))
            )
            if prop is None:
                drops.append(
                    WARNING_DROPPED_PROPERTY.format(node_type=node_type, key=key)
                )
                continue

            if value is None:
                continue
            if prop.multi_value != isinstance(value, list):
                error: str = (
                    ERROR_LIST_REQUIRED
                    if prop.multi_value
                    else ERROR_SINGLE_VALUE_REQUIRED
                )
                raise RecordError(error.format(domain=node_type, name=prop.name))

            kept: list[JsonValue] = []
            for raw in to_list(value):
                parsed: JsonValue = self._get_kept_value(raw, prop, drops)
                if parsed is not None:
                    kept.append(parsed)
            if prop.multi_value and (self.ontology.is_link(prop) or prop.allowed):
                kept = list(dict.fromkeys(kept))
            if kept:
                clean[prop.name] = kept if prop.multi_value else kept[0]

        for prop in self.ontology.get_properties_of(node_type):
            if prop.required and prop.name not in clean:
                raise RecordError(
                    ERROR_MISSING_REQUIRED_PROPERTY.format(
                        domain=node_type, name=prop.name
                    )
                )
            if prop.multi_value:
                clean.setdefault(prop.name, [])
        return clean, drops

    def _get_kept_value(
        self, value: JsonValue, prop: Property, warnings: list[str]
    ) -> str | int | float | JsonObject | None:
        """Returns ``value`` as kept, or ``None`` when it is dropped, adds to ``warnings`` if dropped."""
        if self.ontology.is_link(prop):
            return self._get_link_value(value, prop, warnings)
        if self.ontology.is_nested(prop):
            return self._get_nested_value(value, prop, warnings)
        return self._get_literal_value(value, prop, warnings)

    @staticmethod
    def _get_link_value(
        value: JsonValue, prop: Property, warnings: list[str]
    ) -> str | None:
        target_id: JsonValue = get_link_target_id(value)
        if isinstance(target_id, str):
            target_id = target_id.strip()
        if isinstance(target_id, (dict, list)) or target_id is None or target_id == "":
            warnings.append(
                WARNING_DROPPED_LINK.format(domain=prop.domain, name=prop.name)
            )
            return None
        return str(target_id)

    def _get_nested_value(
        self, value: JsonValue, prop: Property, warnings: list[str]
    ) -> JsonObject | None:
        if not isinstance(value, dict):
            warnings.append(
                WARNING_DROPPED_NON_OBJECT.format(domain=prop.domain, name=prop.name)
            )
            return None
        child, child_warnings = self.validate(
            {JSONLD_TYPE: prop.range, **value}, prop.range
        )
        warnings += child_warnings
        has_properties: bool = any(
            v != [] for k, v in child.items() if k != JSONLD_TYPE
        )
        return child if has_properties else None

    @staticmethod
    def _get_literal_value(
        value: JsonValue, prop: Property, warnings: list[str]
    ) -> str | int | float | None:
        """Returns ``value`` as number for number properties, else text. ``None`` if dropped."""
        if prop.allowed:
            value = _get_allowed_value(value, prop)
        if isinstance(value, (dict, list)):
            warnings.append(
                WARNING_DROPPED_STRUCTURED.format(domain=prop.domain, name=prop.name)
            )
            return None
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            return None

        try:
            text: str = str(value)
            return _get_number(text) if prop.range in NUMBER_RANGES else text
        except ValueError as exc:
            shown = str(value)[:DROPPED_VALUE_SHOWN_LENGTH]
            warnings.append(
                WARNING_DROPPED_VALUE.format(
                    domain=prop.domain, name=prop.name, shown=shown, reason=exc
                )
            )
            return None
