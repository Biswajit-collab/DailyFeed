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
