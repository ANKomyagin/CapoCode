from dataclasses import dataclass, field
from typing import Dict, List
from enum import Enum


class TaskCategory(Enum):
    PLANNING = "planning"
    SUMMARIZATION = "summarization"
    TOOL_PARSING = "tool_parsing"
    CODING = "coding"
    EMBEDDINGS = "embeddings"


@dataclass
class ApiKey:
    id: str
    provider: str
    env_var: str
    type: str
    priority: int
    model_limits: Dict[str, Dict[str, int]]
    actual_key: str = ""


@dataclass
class AppConfig:
    routing_strategy: str
    strategies_config: Dict[str, any]
    keys: List[ApiKey] = field(default_factory=list)

    tool_permissions: Dict[str, str] = field(default_factory=lambda: {
        "run_terminal_command": "ask",
        "read_file": "allow",
        "patch_file": "ask",
        "semantic_code_search": "allow",
    })
    custom_system_prompt: str = ""
