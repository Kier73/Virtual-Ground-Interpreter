"""Tests for the finite relational path to VGI Ground adapter."""
import unittest

from vgi import (
    AmbiguousTransitionError,
    FinitePathStage,
    RelationalPathAdapterError,
    UnknownTransitionError,
    TransitionCompiler,
    ground_from_relational_path,
)


class RelationalPathAdapterTests(unittest.TestCase):
    def test_stage_sequence_runs_as_ordered_path_composition(self):
        rotate = FinitePathStage(
            "rotate", tuple(((x << 1) & 7) | (x >> 2) for x in range(8))
        )
        flip = FinitePathStage("flip", tuple(x ^ 1 for x in range(8)))
        ground = ground_from_relational_path((rotate, flip))
        self.assertTrue(ground.complete)
        result = ground.run(("rotate", "flip"))
        compiled = TransitionCompiler().compile(ground, 2)
        compiled_result = compiled.execute(("rotate", "flip"))
        self.assertEqual(compiled_result.state_trace, result.state_trace)
        self.assertEqual(compiled_result.outputs, result.outputs)
        expected = tuple(
            flip.transitions[rotate.transitions[x]] for x in range(8)
        )
        self.assertEqual(result.final_state, f"q{expected[0]}")
        for initial in range(8):
            first = ground.step(f"q{initial}", "rotate")
            second = ground.step(first.target, "flip")
            self.assertEqual(second.target, f"q{expected[initial]}")

    def test_unknown_and_ambiguous_edges_remain_distinct(self):
        stage = FinitePathStage("partial", (1, None, (0, 2), 3))
        ground = ground_from_relational_path((stage,))
        self.assertEqual(ground.status("q1", "partial"), "unknown")
        self.assertEqual(ground.status("q2", "partial"), "ambiguous")
        with self.assertRaises(UnknownTransitionError):
            ground.step("q1", "partial")
        with self.assertRaises(AmbiguousTransitionError):
            ground.step("q2", "partial")

    def test_metadata_does_not_claim_physical_realization(self):
        stage = FinitePathStage("identity", (0, 1, 2, 3))
        ground = ground_from_relational_path((stage,))
        self.assertFalse(ground.metadata["physical_realization_claim"])
        self.assertTrue(ground.metadata["unknown_and_ambiguous_preserved"])

    def test_mismatched_ground_and_duplicate_actions_refuse(self):
        with self.assertRaises(RelationalPathAdapterError):
            ground_from_relational_path((
                FinitePathStage("a", (0, 1, 2, 3)),
                FinitePathStage("b", (0, 1, 2)),
            ))
        with self.assertRaises(RelationalPathAdapterError):
            ground_from_relational_path((
                FinitePathStage("same", (0, 1, 2, 3)),
                FinitePathStage("same", (1, 0, 3, 2)),
            ))

    def test_invalid_transition_and_initial_state_refuse(self):
        with self.assertRaises(RelationalPathAdapterError):
            FinitePathStage("bad", (0, 1, 2, 4))
        with self.assertRaises(RelationalPathAdapterError):
            FinitePathStage("bad-bool", (0, True, 2, 3))
        with self.assertRaises(RelationalPathAdapterError):
            ground_from_relational_path(
                (FinitePathStage("id", (0, 1, 2, 3)),), initial_state=4
            )


if __name__ == "__main__":
    unittest.main()
