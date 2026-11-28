"""Operation logs and history."""
import os
import tempfile
import unittest

import fakeboard
import oplog


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("PROMICRO_DATA_DIR")
        os.environ["PROMICRO_DATA_DIR"] = tempfile.mkdtemp(prefix="oplog_", dir=fakeboard._TMP_ROOT)

    def tearDown(self):
        os.environ["PROMICRO_DATA_DIR"] = self.old

    def run_op(self, name):
        log = oplog.begin(name)
        oplog.end(0, "ok")
        return log

    def test_newest_first(self):
        self.run_op("first")
        self.run_op("second")
        self.assertEqual([h["operation"] for h in oplog.read_history()], ["second", "first"])

    def test_deleted_log_disappears(self):
        keep = self.run_op("keep")
        gone = self.run_op("gone")
        gone.unlink()
        self.assertEqual([h["operation"] for h in oplog.read_history(with_log_only=True)], ["keep"])
        self.assertEqual(len(oplog.read_history()), 2)          # history.jsonl is not changed
        self.assertTrue(keep.exists())


if __name__ == "__main__":
    unittest.main()
