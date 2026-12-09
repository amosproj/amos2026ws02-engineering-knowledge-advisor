from fastapi import APIRouter

from api.router_builder import ApiRouterBuilder
from model import (
    Answer,
    AnswerFact,
    AnswerRequest,
    AnswerStatus,
    NoAnswerReason,
)
from model.problem import Problem
from services import JsonObject

RESPONSE_DETAIL_200: str = (
    "Successful response. Answer with cited facts, or refusal with examined facts."
)
RESPONSE_DETAIL_422: str = "Request validation failed."
RESPONSE_DETAIL_503: str = "Search is unavailable."

# TODO: remove
# answer requests containing this text and refuse others
MOCK_ANSWERED_TEXT: str = "input tray"

INPUT_TRAY_FACT: AnswerFact = AnswerFact(
    number=1,
    record_id="AG-IT-003",
    cls="AssemblyGroup",
    anchor_id="AG-IT-003",
    text=(
        "AG-IT-003: AssemblyGroup identifier: AG-IT-003; AssemblyGroup name: Input tray;"
        " AssemblyProperties sizeX: 0.8 | definedIn: Machine name: Robot cell"
    ),
    cited=False,
)
LESSON_FACT: AnswerFact = AnswerFact(
    number=2,
    record_id="KI-1",
    cls="KnowledgeItem",
    anchor_id="AG-IT-003",
    text=(
        "AG-IT-003: KnowledgeItem itemType: lesson learned;"
        " KnowledgeProperties statement: Chamfer the nest edges, anodised parts jam on sharp edges.;"
        " KnowledgeProperties recommendation: 0.5 mm chamfer"
        " | appliesTo: AssemblyGroup name: Input tray | definedIn: Machine name: Robot cell"
    ),
    cited=False,
)
EXAMPLE_ANSWERED: Answer = Answer(
    status=AnswerStatus.ANSWERED,
    answer=(
        "The Input tray (AG-IT-003) of the Robot cell has one recorded lesson:"
        " anodised parts jam on sharp nest edges, so chamfer them by 0.5 mm [2]."
    ),
    reason=None,
    facts=[INPUT_TRAY_FACT, LESSON_FACT.model_copy(update={"cited": True})],
    index_complete=True,
)
EXAMPLE_NOTHING_CLOSE: Answer = Answer(
    status=AnswerStatus.NO_GROUNDED_ANSWER,
    answer=None,
    reason=NoAnswerReason.NOTHING_CLOSE,
    facts=[INPUT_TRAY_FACT],
    index_complete=True,
)
EXAMPLE_RETRIEVED: Answer = Answer(
    status=AnswerStatus.RETRIEVED,
    answer=None,
    reason=NoAnswerReason.LLM_UNAVAILABLE,
    facts=[INPUT_TRAY_FACT, LESSON_FACT],
    index_complete=True,
)
EXAMPLES: dict[str, tuple[str, Answer]] = {
    "answered": ("Grounded answer citing fact 2", EXAMPLE_ANSWERED),
    "nothingClose": ("Refused: nothing close enough", EXAMPLE_NOTHING_CLOSE),
    "retrieved": ("Facts only: no LLM configured", EXAMPLE_RETRIEVED),
}


# TODO: remove
def _build_openapi_examples() -> dict[str, JsonObject]:
    return {
        name: {
            "summary": summary,
            "value": example.model_dump(mode="json", by_alias=True),
        }
        for name, (summary, example) in EXAMPLES.items()
    }


v1_answers_router: APIRouter = (
    ApiRouterBuilder().version("v1").add_tags(["answers"]).build()
)


@v1_answers_router.post(
    "/answers",
    responses={
        200: {
            "description": RESPONSE_DETAIL_200,
            "content": {"application/json": {"examples": _build_openapi_examples()}},
        },
        422: {"model": Problem, "description": RESPONSE_DETAIL_422},
        503: {"model": Problem, "description": RESPONSE_DETAIL_503},
    },
)
async def answer_request(body: AnswerRequest) -> Answer:
    """Answers a request from stored knowledge and cites used facts. Refusal is also 200 OK."""
    # TODO remove: requests containing "input tray" are answered, all others are refused
    # TODO: actual routing / orchestration
    if MOCK_ANSWERED_TEXT in body.request.casefold():
        return EXAMPLE_ANSWERED
    return EXAMPLE_NOTHING_CLOSE
