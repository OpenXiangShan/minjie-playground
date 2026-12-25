"""Fresh command outputs, rather than prior logs, must establish restore success."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class QemuVerifierTests(unittest.TestCase):
    def test_old_success_log_cannot_validate_new_restore(self):
        from verify_looppoint_lock_qemu import run_command, require_guest_success, PASS
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'old-restore.out').write_text(PASS + '\nHit GOOD TRAP\n')
            result = run_command([sys.executable, '-c', 'print("no guest completion")'],
                                 root, 'new-restore', timeout=2)
            self.assertEqual(result['stdout_path'], str(root / 'new-restore.out'))
            with self.assertRaises(ValueError):
                require_guest_success(result)

    def test_new_complete_guest_and_recorded_exit_code(self):
        from verify_looppoint_lock_qemu import run_command, require_guest_success, PASS
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = run_command([sys.executable, '-c', f'print({PASS!r}); print("Hit GOOD TRAP")'],
                                 root, 'restore', timeout=2)
            require_guest_success(result)
            record = json.loads((root / 'restore.status.json').read_text())
            self.assertEqual(record['returncode'], 0)
            self.assertFalse(record['timed_out'])
            with self.assertRaises(FileExistsError):
                run_command([sys.executable, '-c', 'print("overwrite")'], root, 'restore', timeout=2)

    def test_failure_and_timeout_do_not_become_pass(self):
        from verify_looppoint_lock_qemu import run_command, require_guest_success, PASS
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaises(RuntimeError):
                run_command([sys.executable, '-c', f'print({PASS!r}); raise SystemExit(9)'],
                            root, 'failed', timeout=2)
            self.assertEqual(json.loads((root / 'failed.status.json').read_text())['returncode'], 9)
            with self.assertRaises(subprocess.TimeoutExpired):
                run_command([sys.executable, '-c', 'import time; time.sleep(1)'],
                            root, 'timeout', timeout=0.01)
            self.assertTrue(json.loads((root / 'timeout.status.json').read_text())['timed_out'])

    def test_bad_trap_overrides_success_text(self):
        from verify_looppoint_lock_qemu import run_command, require_guest_success, PASS
        with tempfile.TemporaryDirectory() as td:
            result = run_command([sys.executable, '-c',
                                  f'print({PASS!r}); print("Hit GOOD TRAP"); print("Hit BAD TRAP")'],
                                 Path(td), 'bad', timeout=2)
            with self.assertRaises(ValueError):
                require_guest_success(result)


if __name__ == '__main__':
    unittest.main()
