from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    tasks: frozenset[str]
    capabilities: frozenset[str]
    max_context_tokens: int
    cost_tier: int  # 1 = lowest relative cost, 3 = highest
    latency_tier: int  # 1 = fastest, 3 = slowest
    enabled: bool = True


@dataclass(frozen=True)
class TaskRequest:
    task_id: str
    task_type: str
    input_tokens: int
    required_capabilities: frozenset[str] = frozenset()
    max_cost_tier: int = 3
    prefer_low_latency: bool = False


@dataclass(frozen=True)
class RouteDecision:
    task_id: str
    selected_model: str | None
    reason: str
    rejected: dict[str, list[str]]


def route_task(task: TaskRequest, catalog: list[ModelSpec]) -> RouteDecision:
    eligible: list[ModelSpec] = []
    rejected: dict[str, list[str]] = {}

    for model in catalog:
        reasons: list[str] = []
        if not model.enabled:
            reasons.append("disabled")
        if task.task_type not in model.tasks:
            reasons.append(f"unsupported_task:{task.task_type}")
        missing = sorted(task.required_capabilities - model.capabilities)
        if missing:
            reasons.append(f"missing_capabilities:{','.join(missing)}")
        if task.input_tokens > model.max_context_tokens:
            reasons.append("context_limit_exceeded")
        if model.cost_tier > task.max_cost_tier:
            reasons.append("cost_tier_exceeded")

        if reasons:
            rejected[model.model_id] = reasons
        else:
            eligible.append(model)

    if not eligible:
        return RouteDecision(
            task_id=task.task_id,
            selected_model=None,
            reason="no_eligible_model",
            rejected=rejected,
        )

    def rank_key(m: ModelSpec) -> tuple[int, int, str]:
        if task.prefer_low_latency:
            return (m.latency_tier, m.cost_tier, m.model_id)
        return (m.cost_tier, m.latency_tier, m.model_id)

    winner = min(eligible, key=rank_key)
    mode = "latency_first" if task.prefer_low_latency else "cost_first"
    return RouteDecision(
        task_id=task.task_id,
        selected_model=winner.model_id,
        reason=f"selected:{mode}:cost={winner.cost_tier},latency={winner.latency_tier}",
        rejected=rejected,
    )


CATALOG = [
    ModelSpec("fast-classifier", frozenset({"classification"}), frozenset({"json"}), 16_000, 1, 1),
    ModelSpec("sql-specialist", frozenset({"sql_gen"}), frozenset({"json", "tool_use"}), 64_000, 2, 2),
    ModelSpec("long-context-reader", frozenset({"summarization"}), frozenset({"long_context"}), 200_000, 3, 3),
]

TASKS = [
    TaskRequest("t1", "classification", 1_200, frozenset({"json"}), max_cost_tier=1, prefer_low_latency=True),
    TaskRequest("t2", "sql_gen", 8_000, frozenset({"json"}), max_cost_tier=2),
    TaskRequest("t3", "summarization", 150_000, frozenset({"long_context"}), max_cost_tier=2),
]

if __name__ == "__main__":
    for req in TASKS:
        decision = route_task(req, CATALOG)
        print(f"{decision.task_id} -> {decision.selected_model} ({decision.reason})")
        if decision.selected_model is None:
            print(f"  rejected: {decision.rejected}")
