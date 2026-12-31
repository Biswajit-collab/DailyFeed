# Route Data Tasks to Specialized AI Models with a Rule-Based Router

> Match each data engineering task to an appropriate AI model using a declarative capability catalog and deterministic routing rules.

*Prepared 2026-12-31 | Requested topic: Route data tasks to specialized AI models with a rule-based router and model-capability catalog*

Choosing one model for every workload forces unnecessary trade-offs between cost, speed, and task fit. A recent Databricks Blog entry titled "Multi-AI on Databricks: the 2026 models and how to choose" (2026-12-21) highlights the Multi-AI principle of using the best model for each job regardless of provider [S4]. Because the available summary only states that framing and does not cover implementation details, this tutorial covers a general, provider-agnostic engineering pattern for routing tasks explicitly.

## Why Multi-AI Needs Explicit Routing

Adopting a Multi-AI mindset means treating models as interchangeable tools selected for the job rather than defaulting to a single endpoint [S4]. In data pipelines, tasks vary sharply: tagging support tickets, generating SQL transformations, and summarizing long runbooks all place different demands on context size, structured output reliability, latency, and budget.

Hardcoding model identifiers directly inside pipeline code creates tight coupling. When a model is deprecated, a budget tightens, or a new specialized model passes internal evaluations, engineers must hunt through scattered DAGs and notebooks to update strings.

Separating routing into two small components—a declarative model-capability catalog and a deterministic router—keeps pipeline logic focused on what a task requires while centralizing which model fulfills it.

## Structure a Model-Capability Catalog

A capability catalog is simply structured metadata describing every approved model your platform can invoke. At minimum, each entry should record a stable identifier, supported task types, explicit capability flags (such as structured JSON output or tool use), maximum context length, relative cost and latency tiers, and an enabled flag for quick kill-switching.

Keep catalog entries grounded in your own evaluations and governance rules rather than vendor marketing claims. Teams often add fields later for data-residency regions, PII eligibility, deprecation dates, or task-specific accuracy tiers as routing requirements mature.

Storing the catalog as version-controlled configuration (for example, YAML, JSON, or a governed table) lets changes go through pull-request review, automated validation, and rollback just like any other data contract.

## Filter Deterministically, Rank Simply, and Audit Rejections

A reliable rule-based router runs in two phases. First, it filters out every model that violates a hard constraint: disabled status, unsupported task type, missing required capability, input size exceeding the context window, or cost tier above the task's ceiling. Treating these as non-negotiable prevents subtle failures such as truncated prompts or budget overruns.

Second, it ranks the surviving candidates with a simple, deterministic sort key—such as cost tier first or latency tier first, ending with the model ID as a stable tie-breaker. Predictable ordering makes unit testing straightforward and ensures the same request produces the same decision across retries.

Just as important is handling the no-match case explicitly. Returning a structured decision with per-model rejection reasons—rather than silently falling back to an expensive or non-compliant model—makes debugging easy and gives platform teams clear observability into unmet task demand. Once deterministic routing is solid, teams can log outcomes and evaluate whether selective learned or semantic routing is even needed later.

## Sample Python

```python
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
```

## What the sample demonstrates

This standard-library Python example models a minimal capability catalog and deterministic router. It demonstrates hard-constraint filtering (enabled status, task type, required capabilities, context window, and cost ceiling), deterministic ranking by either latency or cost priority with model ID tie-breaking, and explicit rejection tracking when no candidate qualifies (as shown by task t3 exceeding max_cost_tier=2). Limits: the catalog uses placeholder model names and relative tier integers rather than real provider benchmarks or pricing, and it intentionally omits network calls, model invocation, accurate token counting, quality evaluations, compliance filters, rate-limit health checks, and fallback retry policies. Production systems should load the catalog from governed configuration and pair the router with live telemetry and approved evaluation results.

## Sources

- [S1] [Confidently plan your migration to the Databricks Lakehouse with Genie Migrate Assessment, now generally available](https://www.databricks.com/blog/confidently-plan-your-migration-databricks-lakehouse-genie-migrate-assessment-now-generally) — Databricks Blog, 2026-12-29
- [S2] [Deconstructing Lakebase](https://www.databricks.com/blog/deconstructing-lakebase) — Databricks Blog, 2026-12-28
- [S3] [Mind the gap between rocket ships and reality](https://www.databricks.com/blog/mind-gap-between-rocket-ships-and-reality) — Databricks Blog, 2026-12-23
- [S4] [Multi-AI on Databricks: the 2026 models and how to choose](https://www.databricks.com/blog/multi-ai-databricks-2026-models-and-how-choose) — Databricks Blog, 2026-12-21
- [S5] [Using Lakebase to make Lakebase more reliable](https://www.databricks.com/blog/using-lakebase-make-lakebase-more-reliable) — Databricks Blog, 2026-12-18
- [S6] [Accelerating Full-Text Search in the Lakehouse with Search Optimization](https://www.databricks.com/blog/accelerating-full-text-search-lakehouse-search-optimization) — Databricks Blog, 2026-12-18

#DataEngineering #MultiAI #MLOps #Python #AIArchitecture
