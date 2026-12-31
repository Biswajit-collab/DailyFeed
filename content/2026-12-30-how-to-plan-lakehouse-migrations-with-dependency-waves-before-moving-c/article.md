# How to Plan Lakehouse Migrations With Dependency Waves Before Moving Code

> A practical, vendor-neutral primer on turning tangled legacy warehouse objects into ordered migration waves.

*Prepared 2026-12-30 | Topic: data engineering, AI, and data platforms*

Databricks published a December 29, 2026 blog announcement stating that Genie Migrate Assessment is now generally available for planning migrations to the Databricks Lakehouse, highlighting the core challenge of navigating accumulated tables, views, and stored procedures [S1]. Because the available summary is brief, this tutorial focuses on the foundational engineering concept behind any migration assessment rather than assuming product-specific internals.

## Why Assessment Comes Before Code Translation

Databricks recently announced the general availability of Genie Migrate Assessment to help teams plan migrations from legacy data warehouses to the Databricks Lakehouse [S1]. Its summary underscores a familiar operational reality: legacy warehouses accumulate years of tables, views, and stored procedures that teams have to sort through before moving workloads [S1].

This article does not cover specific features, UI workflows, or supported dialects inside Genie Migrate Assessment, as those details are not present in the source summary [S1]. Instead, the sections below walk through a general, tool-agnostic method you can apply to any migration discovery phase.

## Model Objects as a Dependency Graph

Translating SQL objects one by one in alphabetical order quickly breaks down when views depend on other views and stored procedures orchestrate downstream refreshes. A more reliable approach is to represent each catalog object as a node and each read or call reference as a directed edge pointing from upstream dependency to downstream consumer.

In practice, building this graph also surfaces two risks early. First, orphan or unreferenced objects stand out as candidates for retirement rather than migration. Second, cyclic dependencies—where two objects reference each other—cannot be sequenced cleanly and require manual refactoring before cutover.

## Separate Wave Planning From Translation Risk

Once dependencies are mapped, topological sorting groups objects into migration waves. Wave 1 contains base tables and source objects with zero internal dependencies. Each subsequent wave contains objects whose upstream prerequisites are already placed in earlier waves, making parallel development and validation much easier to coordinate.

Wave order alone does not capture effort, though. Declarative SQL views generally translate differently from procedural code such as stored procedures, which often carry branching logic, temporary state, or transaction semantics. Flagging object types alongside wave numbers lets teams pair automated inventory checks with targeted engineering review.

## What to Validate Beyond Static SQL

Static definitions only tell part of the story. Real-world migration assessments pair DDL parsing with runtime evidence—such as query history, execution frequency, and downstream BI lineage—to separate business-critical pipelines from dormant artifacts.

Before committing to a cutover schedule, confirm dynamic SQL paths, cross-schema references, and environment-specific permissions that simple static scans miss. Treating assessment as an iterative feedback loop helps teams reduce surprises once actual translation begins.

## Sample Python

```python
from collections import defaultdict, deque
import re

# Synthetic legacy warehouse inventory for illustration
OBJECTS = {
    "raw_orders": ("table", "CREATE TABLE raw_orders (id INT, cust_id INT, amount INT)"),
    "raw_customers": ("table", "CREATE TABLE raw_customers (id INT, region TEXT)"),
    "stg_orders": ("view", "CREATE VIEW stg_orders AS SELECT * FROM raw_orders"),
    "mart_rev": ("view", "SELECT * FROM stg_orders JOIN raw_customers ON 1=1"),
    "sp_close_month": ("procedure", "CALL sp_refresh_audit; SELECT * FROM mart_rev"),
    "sp_refresh_audit": ("procedure", "SELECT * FROM stg_orders"),
}

DEP_RE = re.compile(r"\b(?:FROM|JOIN|CALL)\s+([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE)

def plan_waves(objects):
    deps = {
        name: {
            m.lower()
            for m in DEP_RE.findall(sql)
            if m.lower() in objects and m.lower() != name
        }
        for name, (_, sql) in objects.items()
    }
    downstream = defaultdict(list)
    indegree = {name: len(up) for name, up in deps.items()}
    for name, up in deps.items():
        for upstream in up:
            downstream[upstream].append(name)

    queue = deque(sorted(n for n, deg in indegree.items() if deg == 0))
    waves = []
    while queue:
        wave = list(queue)
        waves.append(wave)
        next_level = []
        for node in wave:
            for child in downstream[node]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    next_level.append(child)
        queue = deque(sorted(next_level))

    blocked = sorted(n for n, deg in indegree.items() if deg > 0)
    review = sorted(n for n, (kind, _) in objects.items() if kind == "procedure")
    return waves, blocked, review

waves, blocked, review = plan_waves(OBJECTS)
for i, wave in enumerate(waves, start=1):
    print(f"Wave {i}: {wave}")
print("Blocked (cycles):", blocked)
print("Manual logic review:", review)
```

## What the sample demonstrates

Using only Python's standard library, this script demonstrates how to extract upstream references from synthetic SQL strings, group tables, views, and stored procedures into topological migration waves via Kahn's algorithm, detect circular dependencies, and flag procedures for manual review. It is strictly illustrative and does not represent Genie Migrate Assessment's internal implementation. Its limits are significant for production SQL: the regex does not parse CTE names, schema-qualified identifiers, quoted names, comments, string literals, or dynamic SQL, and it ignores runtime usage logs and data volumes—tasks that require a proper SQL parser and metadata catalog.

## Sources

- [S1] [Confidently plan your migration to the Databricks Lakehouse with Genie Migrate Assessment, now generally available](https://www.databricks.com/blog/confidently-plan-your-migration-databricks-lakehouse-genie-migrate-assessment-now-generally) — Databricks Blog, 2026-12-29
- [S2] [Deconstructing Lakebase](https://www.databricks.com/blog/deconstructing-lakebase) — Databricks Blog, 2026-12-28
- [S3] [Mind the gap between rocket ships and reality](https://www.databricks.com/blog/mind-gap-between-rocket-ships-and-reality) — Databricks Blog, 2026-12-23
- [S4] [Multi-AI on Databricks: the 2026 models and how to choose](https://www.databricks.com/blog/multi-ai-databricks-2026-models-and-how-choose) — Databricks Blog, 2026-12-21
- [S5] [Using Lakebase to make Lakebase more reliable](https://www.databricks.com/blog/using-lakebase-make-lakebase-more-reliable) — Databricks Blog, 2026-12-18
- [S6] [Accelerating Full-Text Search in the Lakehouse with Search Optimization](https://www.databricks.com/blog/accelerating-full-text-search-lakehouse-search-optimization) — Databricks Blog, 2026-12-18

#DataEngineering #Lakehouse #DataMigration #SQL #Databricks
