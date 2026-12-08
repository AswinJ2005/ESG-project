from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine


@dataclass
class AgentSpec:
    name: str
    display_name: str
    step_order: int
    role: str
    tools: list[str]
    input_schema: dict[str, str]
    output_schema: dict[str, str]
    max_retries: int = 2
    handler: Callable[..., Coroutine[Any, Any, dict[str, Any]]] | None = None
    last_status: str = "idle"
    last_error: str | None = None
    logs: list[str] = field(default_factory=list)


class DynamicAgentRegistry:
    """Dynamic registry tracking all 12 ESG agents, their I/O schemas, tools, status, and logs."""

    def __init__(self):
        self._agents: dict[str, AgentSpec] = {}

    def register(self, spec: AgentSpec) -> None:
        self._agents[spec.name] = spec

    def get(self, name: str) -> AgentSpec:
        if name not in self._agents:
            raise KeyError(f"Agent '{name}' is not registered.")
        return self._agents[name]

    def ordered_agents(self) -> list[AgentSpec]:
        return sorted(self._agents.values(), key=lambda a: a.step_order)

    def append_log(self, name: str, message: str) -> None:
        spec = self.get(name)
        spec.logs = (spec.logs + [message])[-50:]

    def set_status(self, name: str, status: str, error: str | None = None) -> None:
        spec = self.get(name)
        spec.last_status = status
        spec.last_error = error

    def list_metadata(self) -> list[dict[str, Any]]:
        return [
            {
                "name": a.name,
                "display_name": a.display_name,
                "step_order": a.step_order,
                "role": a.role,
                "tools": a.tools,
                "input_schema": a.input_schema,
                "output_schema": a.output_schema,
                "max_retries": a.max_retries,
                "last_status": a.last_status,
                "last_error": a.last_error,
                "logs": a.logs[-10:],
            }
            for a in self.ordered_agents()
        ]


agent_registry = DynamicAgentRegistry()
