import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from brain import memory, semantic


class VectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(memory, "DB", Path(tmp.name) / "notes.db"))
        self.enterContext(patch.dict(os.environ, ROCKY_MEMORY_MODEL=semantic.DEFAULT))
        memory.edit("save", "pet", "My dog is named Coco")
        memory.edit("save", "weather provider", "I prefer SMHI for forecasts")
        for i in range(20):
            memory.edit("save", f"office light {i}", "Warm white lamps")

    def test_missing_model(self):
        with patch.dict(os.environ, ROCKY_MEMORY_MODEL="missing-model"):
            self.assertEqual(memory.recall("Coco")[0][0], "pet")

    @unittest.skipUnless((semantic.ROOT / semantic.DEFAULT / "model.onnx").exists(), "Install MiniLM")
    def test_local_search_and_invalidation(self):
        self.assertEqual(memory.recall("What is my puppy called?")[0][0], "pet")
        self.assertEqual(memory.recall("Should I take an umbrella?")[0][0], "weather provider")
        with closing(sqlite3.connect(memory.DB)) as db:
            def vector():
                return db.execute("SELECT vector FROM memory_vectors WHERE topic='pet'").fetchone()
            original = vector()
            self.assertEqual(len(original[0]), 384 * 4)
            memory.edit("save", "pet", "My dog is named Alex")
            self.assertIsNone(vector())
            memory.recall("puppy")
            self.assertNotEqual(original, vector())
            memory.edit("forget", "pet")
            self.assertIsNone(vector())

    def test_model_change_rebuilds_vectors(self):
        for version, width in [("small", 2), ("large", 5)]:
            with patch.object(semantic, "encoder", return_value=(version, lambda text: b"\0\0\x80?" * width)):
                memory.recall("test")
            with closing(sqlite3.connect(memory.DB)) as db:
                self.assertEqual(db.execute("SELECT DISTINCT model,length(vector) FROM memory_vectors").fetchall(),
                                 [(version, width * 4)])
