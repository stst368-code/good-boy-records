import tempfile
from pathlib import Path
import unittest
from schema_dependency_audit import audit, inspect_schema

class SchemaAuditTests(unittest.TestCase):
    def test_inventory_and_literal_boundaries(self):
        schema=[{"name":"audio","sql":"CREATE TABLE audio(id PRIMARY KEY)"},
                {"name":"source","sql":"CREATE TABLE source(id PRIMARY KEY, a REFERENCES audio(id))"}]
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"use.py").write_text("SELECT * FROM audio\nother_audio\n")
            (root/"test_source.py").write_text("source\n")
            r=audit(schema,root)
            self.assertEqual(r["table_count"],2)
            self.assertEqual(r["declared_fk_columns"],1)
            self.assertEqual(r["tables_without_literal_non_test_reference"],1)
            self.assertEqual(r["tables"][0]["literal_references"][0]["lines"],[1])
            self.assertFalse(r["safe_to_remove"])
    def test_reject_truncated(self):
        with self.assertRaises(ValueError):
            inspect_schema([{"name":"x","sql":"CREATE TABLE x( --- TRUNCATED ---"}])

if __name__=="__main__":
    unittest.main()
