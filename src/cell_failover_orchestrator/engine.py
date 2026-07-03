from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CellTelemetry:
    name: str
    region: str
    healthy: bool
    p95_latency_ms: float
    error_rate: float
    replica_lag_ms: float
    capacity_rps: int
    current_weight_percent: float = 0.0


@dataclass(frozen=True)
class FailoverPolicy:
    latency_slo_ms: float = 300.0
    error_budget: float = 0.01
    replica_lag_budget_ms: float = 2_000.0
    min_healthy_cells: int = 2
    blast_radius_limit_percent: float = 65.0
    hard_error_multiplier: float = 4.0
    hard_lag_multiplier: float = 4.0


@dataclass(frozen=True)
class RoutingTarget:
    cell: str
    region: str
    weight_percent: float
    mode: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class FailoverPlan:
    blocked: bool
    risk_level: str
    targets: tuple[RoutingTarget, ...]
    route53_changes: tuple[dict[str, object], ...]
    explanation: tuple[str, ...]


class FailoverPlanner:
    def __init__(self, policy: FailoverPolicy | None = None):
        self.policy = policy or FailoverPolicy()

    def build_plan(self, cells: list[CellTelemetry]) -> FailoverPlan:
        self._validate(cells)
        scored: list[tuple[CellTelemetry, float, tuple[str, ...]]] = []
        evacuated: list[RoutingTarget] = []

        for cell in cells:
            score, reasons = self._score(cell)
            if score <= 0:
                evacuated.append(
                    RoutingTarget(cell.name, cell.region, 0.0, "evacuated", reasons)
                )
            else:
                scored.append((cell, score, reasons))

        if len(scored) < self.policy.min_healthy_cells:
            return FailoverPlan(
                blocked=True,
                risk_level="blocked",
                targets=tuple(evacuated),
                route53_changes=(),
                explanation=(
                    f"healthy quorum not met: {len(scored)} of {self.policy.min_healthy_cells}",
                    "manual incident commander approval required before DNS mutation",
                ),
            )

        weights = _cap_weights(
            {cell.name: score for cell, score, _ in scored},
            self.policy.blast_radius_limit_percent,
        )

        targets: list[RoutingTarget] = []
        degraded = False
        for cell, _, reasons in scored:
            mode = "active" if not reasons else "degraded"
            degraded = degraded or bool(reasons)
            targets.append(
                RoutingTarget(
                    cell=cell.name,
                    region=cell.region,
                    weight_percent=round(weights[cell.name], 2),
                    mode=mode,
                    reasons=reasons,
                )
            )

        targets.extend(evacuated)
        targets.sort(key=lambda target: target.cell)

        changes = tuple(
            {
                "action": "UPSERT",
                "record": f"{target.cell}.service.internal",
                "region": target.region,
                "weight": target.weight_percent,
            }
            for target in targets
        )

        risk = "degraded" if degraded else "normal"
        if evacuated:
            risk = "emergency" if not degraded else "degraded-emergency"

        return FailoverPlan(
            blocked=False,
            risk_level=risk,
            targets=tuple(targets),
            route53_changes=changes,
            explanation=(
                "weights computed from capacity, latency, error, and replication signals",
                f"per-cell blast radius capped at {self.policy.blast_radius_limit_percent:.1f} percent",
            ),
        )

    def _score(self, cell: CellTelemetry) -> tuple[float, tuple[str, ...]]:
        reasons: list[str] = []

        if not cell.healthy:
            return 0.0, ("health-check-failed",)
        if cell.capacity_rps <= 0:
            return 0.0, ("no-advertised-capacity",)
        if cell.error_rate > self.policy.error_budget * self.policy.hard_error_multiplier:
            return 0.0, ("hard-error-budget-breach",)
        if cell.replica_lag_ms > self.policy.replica_lag_budget_ms * self.policy.hard_lag_multiplier:
            return 0.0, ("hard-replica-lag-breach",)

        latency_factor = min(1.0, self.policy.latency_slo_ms / max(cell.p95_latency_ms, 1.0))
        if cell.p95_latency_ms > self.policy.latency_slo_ms:
            reasons.append("latency-slo-breach")

        error_factor = max(0.10, 1.0 - (cell.error_rate / self.policy.error_budget) * 0.40)
        if cell.error_rate > self.policy.error_budget:
            reasons.append("error-budget-breach")

        lag_factor = max(0.10, 1.0 - (cell.replica_lag_ms / self.policy.replica_lag_budget_ms) * 0.30)
        if cell.replica_lag_ms > self.policy.replica_lag_budget_ms:
            reasons.append("replica-lag-budget-breach")

        return cell.capacity_rps * latency_factor * error_factor * lag_factor, tuple(reasons)

    @staticmethod
    def _validate(cells: list[CellTelemetry]) -> None:
        if not cells:
            raise ValueError("at least one cell is required")
        names = [cell.name for cell in cells]
        if len(set(names)) != len(names):
            raise ValueError("cell names must be unique")
        for cell in cells:
            if cell.error_rate < 0:
                raise ValueError(f"{cell.name} has negative error_rate")
            if cell.p95_latency_ms < 0 or cell.replica_lag_ms < 0:
                raise ValueError(f"{cell.name} has negative latency or lag")


def _cap_weights(scores: dict[str, float], cap_percent: float) -> dict[str, float]:
    if cap_percent <= 0:
        raise ValueError("cap_percent must be positive")
    if cap_percent * len(scores) < 100:
        raise ValueError("cap_percent is too low for number of eligible cells")

    remaining = set(scores)
    fixed: dict[str, float] = {}

    while remaining:
        remaining_budget = 100.0 - sum(fixed.values())
        total_score = sum(scores[name] for name in remaining)
        overflow = {
            name
            for name in remaining
            if (scores[name] / total_score) * remaining_budget > cap_percent
        }
        if not overflow:
            for name in remaining:
                fixed[name] = (scores[name] / total_score) * remaining_budget
            break
        for name in overflow:
            fixed[name] = cap_percent
        remaining -= overflow

    return fixed
