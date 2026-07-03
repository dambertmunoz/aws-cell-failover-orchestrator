import unittest

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cell_failover_orchestrator import CellTelemetry, FailoverPlanner, FailoverPolicy


class FailoverPlannerTests(unittest.TestCase):
    def test_evacuates_unhealthy_cell_and_caps_blast_radius(self):
        planner = FailoverPlanner(
            FailoverPolicy(min_healthy_cells=2, blast_radius_limit_percent=60.0)
        )

        plan = planner.build_plan(
            [
                CellTelemetry("cell-a", "us-east-1", True, 110, 0.001, 80, 2000),
                CellTelemetry("cell-b", "us-west-2", False, 900, 0.500, 9000, 1000),
                CellTelemetry("cell-c", "eu-west-1", True, 180, 0.003, 120, 500),
            ]
        )

        weights = {target.cell: target.weight_percent for target in plan.targets}
        self.assertFalse(plan.blocked)
        self.assertEqual(plan.risk_level, "emergency")
        self.assertEqual(weights["cell-b"], 0.0)
        self.assertLessEqual(weights["cell-a"], 60.0)
        self.assertAlmostEqual(sum(weights.values()), 100.0)
        self.assertEqual(len(plan.route53_changes), 3)

    def test_blocks_when_quorum_is_missing(self):
        planner = FailoverPlanner(FailoverPolicy(min_healthy_cells=2))

        plan = planner.build_plan(
            [
                CellTelemetry("cell-a", "us-east-1", True, 100, 0.002, 100, 1000),
                CellTelemetry("cell-b", "us-west-2", True, 100, 0.080, 100, 1000),
            ]
        )

        self.assertTrue(plan.blocked)
        self.assertEqual(plan.risk_level, "blocked")
        self.assertEqual(plan.route53_changes, ())

    def test_marks_lagged_cell_as_degraded_not_evacuated_until_hard_budget(self):
        planner = FailoverPlanner(FailoverPolicy(replica_lag_budget_ms=1000))

        plan = planner.build_plan(
            [
                CellTelemetry("cell-a", "us-east-1", True, 100, 0.002, 1500, 1000),
                CellTelemetry("cell-b", "us-west-2", True, 100, 0.002, 100, 1000),
            ]
        )

        by_cell = {target.cell: target for target in plan.targets}
        self.assertFalse(plan.blocked)
        self.assertEqual(by_cell["cell-a"].mode, "degraded")
        self.assertIn("replica-lag-budget-breach", by_cell["cell-a"].reasons)


if __name__ == "__main__":
    unittest.main()
