"""Tests for VGI execution of joint symbolic observations."""
import unittest

from vgi import (
    FiniteObserverStage,
    RelationalObservationAdapterError,
    TransitionCompiler,
    ground_from_observers,
)


class RelationalObservationAdapterTests(unittest.TestCase):
    def test_shared_e_cpu_manifest_round_trip_and_digest_refusal(self):
        observer = FiniteObserverStage("shared-observer", ("north", "south", None, "north"))
        manifest = observer.to_manifest()
        restored = FiniteObserverStage.from_manifest(manifest)
        self.assertEqual(restored, observer)
        self.assertEqual(restored.digest, observer.digest)
        self.assertEqual(observer.digest, "09408e9d2e5f1f7c9c3b225cc306cb4303897b8637590402d9f1379a0b0229eb")
        tampered = dict(manifest)
        tampered["labels"] = ["north", "north", None, "north"]
        with self.assertRaises(RelationalObservationAdapterError):
            FiniteObserverStage.from_manifest(tampered)

    def test_joint_observers_emit_unique_signatures_without_changing_state(self):
        a = FiniteObserverStage("observer-a", ("0", "0", "1", "1"))
        b = FiniteObserverStage("observer-b", ("0", "1", "0", "1"))
        ground = ground_from_observers((a, b))
        self.assertTrue(ground.complete)
        self.assertTrue(ground.metadata["observation_only"])
        self.assertTrue(ground.metadata["state_preserving"])
        self.assertFalse(ground.metadata["physical_realization_claim"])

        signatures = set()
        for index in range(4):
            state = f"q{index}"
            first = ground.step(state, "observe/observer-a")
            second = ground.step(first.target, "observe/observer-b")
            self.assertEqual(first.target, state)
            self.assertEqual(second.target, state)
            signatures.add((first.output, second.output))
        self.assertEqual(len(signatures), 4)

    def test_joint_observation_path_compiles_to_signal8_ir(self):
        a = FiniteObserverStage("a", (0, 0, 1, 1))
        b = FiniteObserverStage("b", (0, 1, 0, 1))
        ground = ground_from_observers((a, b), initial_state=2)
        actions = ("observe/a", "observe/b")
        interpreted = ground.run(actions)
        compiled = TransitionCompiler().compile(ground, 2).execute(actions)
        self.assertEqual(compiled.state_trace, interpreted.state_trace)
        self.assertEqual(compiled.outputs, interpreted.outputs)
        self.assertEqual(compiled.final_state, "q2")

    def test_more_than_eight_symbols_use_multiple_base_eight_channels(self):
        labels = tuple(f"symbol-{i}" for i in range(10))
        a = FiniteObserverStage("wide-a", labels)
        b = FiniteObserverStage("wide-b", tuple(reversed(labels)))
        ground = ground_from_observers((a, b))
        self.assertEqual(len(ground.channels), 2)
        for index in range(10):
            step = ground.step(f"q{index}", "observe/wide-a")
            self.assertEqual(len(step.output), 2)
            self.assertTrue(all(0 <= digit <= 7 for digit in step.output))

    def test_mismatched_grounds_and_duplicate_observers_refuse(self):
        a = FiniteObserverStage("a", (0, 1, 0, 1))
        with self.assertRaises(RelationalObservationAdapterError):
            ground_from_observers((a, FiniteObserverStage("b", (0, 1))))
        with self.assertRaises(RelationalObservationAdapterError):
            ground_from_observers((a, FiniteObserverStage("a", (1, 0, 1, 0))))

    def test_invalid_initial_state_refuses(self):
        a = FiniteObserverStage("a", (0, 1))
        b = FiniteObserverStage("b", (1, 0))
        with self.assertRaises(RelationalObservationAdapterError):
            ground_from_observers((a, b), initial_state=2)


if __name__ == "__main__":
    unittest.main()
