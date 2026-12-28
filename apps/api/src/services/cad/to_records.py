from uuid import uuid4

from services import JsonObject
from services.cad.model import BoundingBox, CadDefinition, CadModel, CadOccurrence
from services.ograg.ontology import JSONLD_TYPE, ClassName, PropertyName

type CadRecords = dict[str, JsonObject]


def to_records(model: CadModel, machine_id: str) -> CadRecords:
    """One ``AssemblyGroup`` per definition, one ``AssemblyInstance`` per occurrence.

    Every root is ``rootOf`` the machine. a machine allows one, so the store refuses a model with several.
    """
    group_ids: dict[str, str] = {}
    groups: dict[str, JsonObject] = {}
    for occurrence in model.occurrences:
        if occurrence.definition_id in group_ids:
            continue
        group_id: str = uuid4().hex
        group_ids[occurrence.definition_id] = group_id
        groups[group_id] = _group(model, occurrence, machine_id)

    instance_ids: dict[str, str] = {}
    paths: dict[str, str] = {}
    instances: dict[str, JsonObject] = {}
    for occurrence in model.occurrences:
        name: str = occurrence.instance_name or occurrence.name
        parent_id: str | None = occurrence.parent_id
        path: str = f"{paths[parent_id]}/{name}" if parent_id else name
        instance_id: str = uuid4().hex
        instance_ids[occurrence.id], paths[occurrence.id] = instance_id, path
        instances[instance_id] = {
            JSONLD_TYPE: ClassName.ASSEMBLY_INSTANCE,
            PropertyName.NAME: name,
            PropertyName.INSTANCE_OF: group_ids[occurrence.definition_id],
            **(
                {PropertyName.PART_OF: instance_ids[parent_id]}
                if parent_id
                else {PropertyName.ROOT_OF: machine_id}
            ),
            PropertyName.OCCURRENCE_ID: occurrence.id,
            PropertyName.PATH: path,
        }

    return groups | instances


def _group(model: CadModel, occurrence: CadOccurrence, machine_id: str) -> JsonObject:
    definition: CadDefinition = model.definitions[occurrence.definition_id]
    # an unnamed definition takes the name its first occurrence shows
    name: str = definition.name or occurrence.name
    group: JsonObject = {
        JSONLD_TYPE: ClassName.ASSEMBLY_GROUP,
        PropertyName.IDENTIFIER: name,
        PropertyName.NAME: name,
        PropertyName.DEFINED_IN: machine_id,
    }
    if sizes := _sizes(definition.bounding_box):
        group[PropertyName.PROPERTIES] = sizes
    return group


def _sizes(box: BoundingBox | None) -> JsonObject:
    if box is None:
        return {}
    size_x, size_y, size_z = box.size
    return {
        PropertyName.SIZE_X: size_x,
        PropertyName.SIZE_Y: size_y,
        PropertyName.SIZE_Z: size_z,
    }
