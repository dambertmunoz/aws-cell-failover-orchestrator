# AWS Cell Failover Orchestrator

Deterministic multi-region failover planner for cell-based AWS backends.

This project models the part of a resilient backend that usually gets hand-waved: how to shift Route53 weighted traffic when cells have different capacity, latency, error-rate, and replica-lag signals. It is intentionally credential-free so the policy can run in CI before touching production DNS.

## Staff-level focus

- Cell-based architecture with quorum-aware routing decisions.
- Error, latency, lag, and capacity budgets modeled separately.
- Blast-radius limits so a single healthy region cannot silently absorb unsafe traffic.
- Route53-style change sets emitted from deterministic core logic.
- Tests for evacuation, quorum blocking, degradation, and weight capping.

## Run

```bash
PYTHONPATH=src python -m unittest discover -s tests
```

## Example

```python
from cell_failover_orchestrator import CellTelemetry, FailoverPolicy, FailoverPlanner

planner = FailoverPlanner(FailoverPolicy(blast_radius_limit_percent=60))
plan = planner.build_plan([
    CellTelemetry("cell-a", "us-east-1", True, 120, 0.002, 120, 800),
    CellTelemetry("cell-b", "us-west-2", False, 900, 0.250, 30000, 500),
    CellTelemetry("cell-c", "eu-west-1", True, 180, 0.004, 220, 600),
])

print(plan.risk_level)
print(plan.route53_changes)
```

## Author

Dambert Munoz

Email: [dmsantillana2705@gmail.com](mailto:dmsantillana2705@gmail.com)

## License

MIT
