"""Sampling suitability is advisory, separate from data integrity validation."""
import unittest


class SamplingCompatibilityTests(unittest.TestCase):
    def check(self, **context):
        from sampling_compatibility import check_sampling_compatibility
        result = check_sampling_compatibility(context)
        self.assertEqual(result['decision'], 'continue')
        self.assertTrue(all(w['severity'] == 'warning' for w in result['warnings']))
        return {w['code'] for w in result['warnings']}

    def test_single_thread_simpoint_needs_no_suitability_warning(self):
        self.assertEqual(self.check(program_type='single_program_single_thread',
                                    sampling_method='simpoint'), set())

    def test_multithread_simpoint_warns_and_continues(self):
        codes = self.check(program_type='single_program_multithread', sampling_method='simpoint',
                           feature_policy={'thread_identity': 'thread'})
        self.assertIn('SIMPOINT_MULTITHREAD_PROGRESS', codes)

    def test_multiprogram_requires_joint_phase_validation(self):
        codes = self.check(program_type='multiprogram_single_thread', sampling_method='simpoint')
        self.assertIn('SIMPOINT_MULTIPROGRAM_INTERFERENCE', codes)

    def test_barrierpoint_requires_confirmed_global_barriers(self):
        base = {'program_type': 'single_program_multithread', 'sampling_method': 'barrierpoint',
                'feature_policy': {'thread_identity': 'thread'}}
        self.assertIn('GLOBAL_BARRIERS_NOT_CONFIRMED', self.check(**base))
        self.assertNotIn('GLOBAL_BARRIERS_NOT_CONFIRMED',
                         self.check(**base, parallel_structure='global_barriers',
                                    properties={'global_barriers': True}))
        self.assertIn('GLOBAL_BARRIERS_NOT_CONFIRMED',
                      self.check(**base, parallel_structure='global_barriers',
                                 properties={'global_barriers': False}))

    def test_looppoint_dynamic_schedule_and_unconfirmed_markers_warn(self):
        codes = self.check(program_type='single_program_multithread', sampling_method='looppoint',
                           parallel_structure='dynamic_tasks',
                           feature_policy={'thread_identity': 'thread'})
        self.assertIn('LOOP_WORK_MARKERS_NOT_CONFIRMED', codes)
        self.assertIn('DYNAMIC_SCHEDULE_REQUIRES_VALIDATION', codes)

    def test_unknown_types_methods_and_missing_fields_remain_advisory(self):
        self.assertIn('PROGRAM_TYPE_UNKNOWN', self.check())
        codes = self.check(program_type='future_workload', sampling_method='future_method')
        self.assertIn('PROGRAM_TYPE_UNKNOWN', codes)
        self.assertIn('SAMPLING_METHOD_UNKNOWN', codes)

    def test_hart_identity_requires_binding_without_rejecting_thread_migration(self):
        base = {'program_type': 'single_program_multithread', 'sampling_method': 'looppoint',
                'properties': {'stable_work_markers': True},
                'feature_policy': {'thread_identity': 'hart'}}
        self.assertIn('HART_THREAD_MAPPING_NOT_CONFIRMED', self.check(**base))
        self.assertNotIn('HART_THREAD_MAPPING_NOT_CONFIRMED',
                         self.check(**base, execution={'fixed_thread_binding': True}))

    def test_single_thread_with_many_available_harts_is_not_a_contradiction(self):
        base = {'program_type': 'single_program_single_thread', 'sampling_method': 'simpoint'}
        self.assertEqual(self.check(**base, execution={'harts': 8, 'total_threads': 1}), set())
        self.assertIn('DECLARATION_INCONSISTENT',
                      self.check(**base, execution={'total_threads': 2}))

    def test_invalid_json_object_is_an_input_error_not_a_suitability_warning(self):
        from sampling_compatibility import check_sampling_compatibility
        with self.assertRaises(ValueError):
            check_sampling_compatibility([])


if __name__ == '__main__':
    unittest.main()
