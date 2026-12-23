"""Services interfaces. Each implementation should be in a subpackage of its own.

Import interfaces from here (``from services import RecordStore``). They are defined in one module per domain:

| Module                         | Interfaces                                                                 |
|--------------------------------|----------------------------------------------------------------------------|
| ``services.json_types``        | ``JsonValue``, ``JsonObject`` (parsed JSON)                                     |
| ``services.database``          | ``Tx``, ``ConflictError``, ``UnstorableValueError`` (shared by all stores) |
| ``services.records``           | ``RecordStore``, ``IndexQueue``                                            |
| ``services.search``            | ``KnowledgeIndex``, ``SearchMode``, ``Confidence``                         |
| ``services.hypergraph``        | ``GraphStore``, ``Lane``                                                   |
| ``services.vectors``           | ``VectorStore``, ``VectorCountMismatchError``                              |
| ``services.embedding_service`` | ``EmbeddingService``, ``EmbeddingError``                                   |
| ``services.llm_service``       | ``LLMService``, chat messages and tools, ``LLMError`` and its subclasses    |
| ``services.harness_service``   | ``HarnessService``, requests, events, ``Tool``, ``ToolRegistry``, ``ToolError``, ``RecordNavigator`` |

The interface modules import each other by module (``from services.database import Tx``): they are loaded while
this file runs. Implementations live in subpackages and inherit from their interface. ``tests/fakes.py``
implements interfaces in memory for the tests.
"""

from services.database import ConflictError as ConflictError
from services.database import Tx as Tx
from services.database import UnstorableValueError as UnstorableValueError
from services.embedding_service import EmbeddingError as EmbeddingError
from services.embedding_service import EmbeddingService as EmbeddingService
from services.harness_service import INTERNAL_ERROR_DETAIL as INTERNAL_ERROR_DETAIL
from services.harness_service import DoneEvent as DoneEvent
from services.harness_service import ErrorEvent as ErrorEvent
from services.harness_service import HarnessErrorCode as HarnessErrorCode
from services.harness_service import HarnessEvent as HarnessEvent
from services.harness_service import HarnessEventType as HarnessEventType
from services.harness_service import HarnessReasoningEvent as HarnessReasoningEvent
from services.harness_service import HarnessRequest as HarnessRequest
from services.harness_service import HarnessService as HarnessService
from services.harness_service import HistoryMessage as HistoryMessage
from services.harness_service import KnowledgeLookup as KnowledgeLookup
from services.harness_service import MachineLookup as MachineLookup
from services.harness_service import RecordNavigator as RecordNavigator
from services.harness_service import TextEvent as TextEvent
from services.harness_service import Tool as Tool
from services.harness_service import ToolCallEvent as ToolCallEvent
from services.harness_service import ToolError as ToolError
from services.harness_service import ToolRegistry as ToolRegistry
from services.harness_service import ToolResultEvent as ToolResultEvent
from services.hypergraph import FactRow as FactRow
from services.hypergraph import FactView as FactView
from services.hypergraph import GraphStore as GraphStore
from services.hypergraph import HypernodeSpec as HypernodeSpec
from services.hypergraph import HypernodeView as HypernodeView
from services.hypergraph import Lane as Lane
from services.json_types import JsonObject as JsonObject
from services.json_types import JsonValue as JsonValue
from services.llm_service import MAX_MESSAGE_CHARACTERS as MAX_MESSAGE_CHARACTERS
from services.llm_service import MAX_PROMPT_CHARACTERS as MAX_PROMPT_CHARACTERS
from services.llm_service import AssistantMessage as AssistantMessage
from services.llm_service import ChatMessage as ChatMessage
from services.llm_service import ChatRequest as ChatRequest
from services.llm_service import ChatResponse as ChatResponse
from services.llm_service import ContextLengthError as ContextLengthError
from services.llm_service import FinishReason as FinishReason
from services.llm_service import InvalidLLMRequestError as InvalidLLMRequestError
from services.llm_service import InvalidProviderError as InvalidProviderError
from services.llm_service import LLMError as LLMError
from services.llm_service import LLMErrorCode as LLMErrorCode
from services.llm_service import LLMService as LLMService
from services.llm_service import MessageRole as MessageRole
from services.llm_service import (
    ProviderAuthenticationError as ProviderAuthenticationError,
)
from services.llm_service import ProviderDisabledError as ProviderDisabledError
from services.llm_service import ProviderInfo as ProviderInfo
from services.llm_service import ProviderRateLimitError as ProviderRateLimitError
from services.llm_service import ProviderTimeoutError as ProviderTimeoutError
from services.llm_service import ProviderUnavailableError as ProviderUnavailableError
from services.llm_service import ResponseFormat as ResponseFormat
from services.llm_service import SystemMessage as SystemMessage
from services.llm_service import TokenUsage as TokenUsage
from services.llm_service import ToolCall as ToolCall
from services.llm_service import ToolDefinition as ToolDefinition
from services.llm_service import ToolMessage as ToolMessage
from services.llm_service import UnsupportedModelError as UnsupportedModelError
from services.llm_service import UserMessage as UserMessage
from services.records import IndexQueue as IndexQueue
from services.records import Link as Link
from services.records import QueueEntry as QueueEntry
from services.records import Record as Record
from services.records import RecordError as RecordError
from services.records import RecordLinkedError as RecordLinkedError
from services.records import RecordStore as RecordStore
from services.records import StaleVersionError as StaleVersionError
from services.search import Confidence as Confidence
from services.search import KnowledgeIndex as KnowledgeIndex
from services.search import Retrieval as Retrieval
from services.search import SearchMode as SearchMode
from services.vectors import VectorCountMismatchError as VectorCountMismatchError
from services.vectors import VectorKind as VectorKind
from services.vectors import VectorStore as VectorStore
