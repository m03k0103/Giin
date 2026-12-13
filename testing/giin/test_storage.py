# -*- coding: utf-8 -*-
"""
test_storage.py - storage.py の読込・アトミック保存・退避/復元単体テスト
"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from giin import storage


class TestStorage(unittest.TestCase):
    def test_load_diet_data_missing_and_corrupted(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, 'missing.js')
            self.assertIsNone(storage.load_diet_data(missing_path))

            corrupt_path = os.path.join(tmpdir, 'corrupt.js')
            with open(corrupt_path, 'w', encoding='utf-8') as f:
                f.write('window.DIET_DATA = { invalid json ;')

            stderr_buf = io.StringIO()
            with redirect_stderr(stderr_buf):
                loaded = storage.load_diet_data(corrupt_path)
            self.assertIsNone(loaded)
            self.assertIn('読み込みに失敗しました', stderr_buf.getvalue())

    def test_atomic_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = os.path.join(tmpdir, 'data.js')
            payload = {'members': [{'id': '001', 'name': 'テスト議員'}]}
            self.assertTrue(storage.atomic_save_diet_data(target, payload))
            self.assertFalse(os.path.exists(target + '.tmp'))
            loaded = storage.load_diet_data(target)
            self.assertEqual(loaded, payload)

    def test_backup_and_restore_full_data(self):
        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                os.chdir(tmpdir)
                small_data = {'members': [{'id': f'{i:03d}'} for i in range(5)]}
                storage.atomic_save_diet_data('data.js', small_data)
                self.assertFalse(storage.backup_existing_full_data())
                self.assertFalse(os.path.exists('data_full.js'))

                stderr_buf = io.StringIO()
                with redirect_stderr(stderr_buf):
                    self.assertFalse(storage.restore_full_data())
                self.assertIn('data_full.js', stderr_buf.getvalue())

                full_data = {'members': [{'id': f'{i:03d}'} for i in range(25)]}
                storage.atomic_save_diet_data('data.js', full_data)
                self.assertTrue(storage.backup_existing_full_data())
                self.assertTrue(os.path.exists('data_full.js'))

                # data.js をテストデータで上書き後、data_full.js から復元できること
                storage.atomic_save_diet_data('data.js', small_data)
                self.assertTrue(storage.restore_full_data())
                restored = storage.load_diet_data('data.js')
                self.assertEqual(len(restored['members']), 25)
            finally:
                os.chdir(orig_cwd)


if __name__ == '__main__':
    unittest.main()
