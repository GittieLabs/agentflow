"""
AgentFlow — Context engineering framework for multi-agent systems.

A framework-agnostic toolkit for building multi-agent workflows with:
- Markdown + YAML front-matter config files (.prompt.md, .workflow.md)
- Pluggable LLM providers (Anthropic, OpenAI, Google)
- Hybrid routing (YAML rules + LLM fallback)
- DAG-based workflow execution (sync/parallel/async nodes)
- Session scratchpads and long-term memory
"""
from agentflow.types import (
    AgentResponse,
    Message,
    NodeMode,
    NodeOutput,
    Role,
    ToolCall,
    ToolResult,
)
from agentflow.protocols import (
    EventHandler,
    LLMProvider,
    MemoryStore,
    StorageBackend,
    ToolDispatcher,
)
from agentflow.agent import AgentExecutor, ContextAssembler, PromptTemplate
from agentflow.agent.tool_runner import ToolApproval, ToolApprovalRequest, ToolApprover
from agentflow.config import AgentConfig, ConfigLoader, DomainConfig, RouterConfig, WorkflowConfig
from agentflow.events import (
    DOMAIN_ROUTED,
    EventBus,
    HANDLER_RESULT,
    LLM_CALL_STARTED,
    LLM_CALL_COMPLETED,
    LOOP_LIMIT_REACHED,
    NODE_STARTED,
    NODE_COMPLETED,
    NODE_SKIPPED,
    PATH_CHOSEN,
    PLACE_CHOSEN,
    TOOL_APPROVAL,
    TOOL_CALLED,
    TOOL_RESULT,
    WORKFLOW_STARTED,
    WORKFLOW_COMPLETED,
    ERROR,
)
from agentflow.storage import FileSystemStorage, InMemoryStorage, S3Storage
from agentflow.tools import (
    HTTPToolDispatcher,
    LocalToolDispatcher,
    ToolRegistry,
    handler,
    tool,
)
from agentflow.providers import (
    AnthropicProvider,
    GoogleGenAIProvider,
    MockLLMProvider,
    OpenAICompatProvider,
    OpenAIResponsesProvider,
)
from agentflow.session import ArtifactStore, HistoryPersistence, MultiUserHistory, Scratchpad, Session, SessionManager
from agentflow.orchestration import ComplexityClassifier, DAGExecutor, Plan, PlanStep
from agentflow.memory import FileMemory, MemoryManager, VectorMemory
from agentflow.router import DomainRouter, RouterEngine, RoutingResult, RuleConditionError, RuleEvaluator
from agentflow.workflow import NodeRunner, WorkflowDAG, WorkflowExecutor, WorkflowNodeError
from agentflow.parsing import JSONResponseError, parse_json_response
from agentflow.results import ResultError
from agentflow.transcript import messages_from_json, messages_to_json
from agentflow.project import Project, ProjectError

__all__ = [
    # Types
    "AgentResponse",
    "Message",
    "NodeMode",
    "NodeOutput",
    "Role",
    "ToolCall",
    "ToolResult",
    # Protocols
    "EventHandler",
    "LLMProvider",
    "MemoryStore",
    "StorageBackend",
    "ToolDispatcher",
    # Agent
    "AgentExecutor",
    "ContextAssembler",
    "PromptTemplate",
    "ToolApproval",
    "ToolApprovalRequest",
    "ToolApprover",
    # Config
    "AgentConfig",
    "ConfigLoader",
    "DomainConfig",
    "RouterConfig",
    "WorkflowConfig",
    # Events
    "DOMAIN_ROUTED",
    "EventBus",
    "HANDLER_RESULT",
    "LLM_CALL_STARTED",
    "LLM_CALL_COMPLETED",
    "LOOP_LIMIT_REACHED",
    "NODE_STARTED",
    "NODE_COMPLETED",
    "NODE_SKIPPED",
    "PATH_CHOSEN",
    "PLACE_CHOSEN",
    "TOOL_APPROVAL",
    "TOOL_CALLED",
    "TOOL_RESULT",
    "WORKFLOW_STARTED",
    "WORKFLOW_COMPLETED",
    "ERROR",
    # Storage
    "FileSystemStorage",
    "InMemoryStorage",
    "S3Storage",
    # Tools
    "HTTPToolDispatcher",
    "LocalToolDispatcher",
    "ToolRegistry",
    "handler",
    "tool",
    # Providers
    "AnthropicProvider",
    "GoogleGenAIProvider",
    "MockLLMProvider",
    "OpenAICompatProvider",
    "OpenAIResponsesProvider",
    # Session
    "ArtifactStore",
    "HistoryPersistence",
    "MultiUserHistory",
    "Scratchpad",
    "Session",
    "SessionManager",
    # Orchestration
    "ComplexityClassifier",
    "DAGExecutor",
    "Plan",
    "PlanStep",
    # Telemetry
    "LangfuseEventHandler",
    # Memory
    "FileMemory",
    "MemoryManager",
    "VectorMemory",
    # Router
    "DomainRouter",
    "RouterEngine",
    "RoutingResult",
    "RuleEvaluator",
    "RuleConditionError",
    # Workflow
    "NodeRunner",
    "WorkflowDAG",
    "WorkflowExecutor",
    "WorkflowNodeError",
    # Parsing
    "JSONResponseError",
    "parse_json_response",
    # Named results
    "ResultError",
    # Projects
    "Project",
    "ProjectError",
    # Transcripts
    "messages_from_json",
    "messages_to_json",
]

def __getattr__(name: str):
    """Lazy import for optional telemetry extras to avoid hard import failures."""
    if name == "LangfuseEventHandler":
        from agentflow.telemetry import LangfuseEventHandler
        return LangfuseEventHandler
    raise AttributeError(f"module 'agentflow' has no attribute {name!r}")


__version__ = "0.26.0"
