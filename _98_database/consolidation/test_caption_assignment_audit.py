import sqlite3
import unittest
from caption_assignment_audit import pages, proposal_statement
H="a"*64
class CaptionAuditTests(unittest.TestCase):
    def test_source_guards_fallback_holds_and_pagination(self):
        db=sqlite3.connect(":memory:")
        db.executescript("""
        CREATE TABLE generations(id TEXT PRIMARY KEY,audio_id TEXT);
        CREATE TABLE gbr_catalogue_recording_assignments(generation_id TEXT PRIMARY KEY,caption_id TEXT,variant_key TEXT);
        CREATE TABLE gbr_cloud_projects(generation_id TEXT PRIMARY KEY,source_sha256 TEXT,source_json TEXT);
        CREATE TABLE generation_metadata(generation_id TEXT PRIMARY KEY,yaml_sha256 TEXT,parsed_json TEXT);
        CREATE TABLE generation_output_links(run_id TEXT,review_generation_id TEXT,artifact_id TEXT);
        CREATE TABLE generation_runs(id TEXT PRIMARY KEY,template_id TEXT);
        CREATE TABLE gbr_catalogue_run_captions(run_id TEXT PRIMARY KEY,caption_id TEXT);
        CREATE TABLE generation_artifacts(id TEXT PRIMARY KEY,run_id TEXT,kind TEXT,sha256 TEXT);
        CREATE TABLE gbr_catalogue_caption_identity(caption_id TEXT PRIMARY KEY);
        INSERT INTO gbr_catalogue_caption_identity VALUES('c1'),('c2');
        INSERT INTO generations VALUES('g1','audio'),('g2','audio'),('g3','audio'),('g4','audio'),('g5','audio'),('g6','audio');
        INSERT INTO gbr_catalogue_recording_assignments VALUES('g1',NULL,'variant1'),('g6','c2','variant6');
        INSERT INTO generation_runs VALUES('r1','c1'),('r2','gbr-music-full'),('r3','c1'),('r4','c1');
        INSERT INTO gbr_catalogue_run_captions VALUES('r2','c1');
        INSERT INTO generation_output_links VALUES('r1','g1','a1'),('r2','g2','a2'),('r3','g3','a3'),('r4','g4','a4');
        INSERT INTO generation_metadata VALUES('g3','yaml','{"caption_template_id":"c2"}'),('g5','yaml','{"caption_template_id":"unknown"}');
        """)
        for g in (1,2,3,4):
            db.execute("INSERT INTO gbr_cloud_projects VALUES(?,?,?)",(f"g{g}",H,"{}"))
            db.execute("INSERT INTO generation_artifacts VALUES(?,?,?,?)",(f"a{g}",f"r{g}","audio",H if g<4 else "b"*64))
        rows=list(pages(db,2))
        self.assertEqual([r["generation_id"] for r in rows],["g1","g2","g3","g4","g5"])
        self.assertEqual([r["status"] for r in rows],["exact_candidate","exact_candidate","hold_conflict","hold_source_unverified","hold_unknown_caption"])
        self.assertEqual(rows[0]["variant_key"],"variant1")
        self.assertIsNone(rows[1]["assignment_id"])
        self.assertIsNone(db.execute("SELECT caption_id FROM gbr_catalogue_recording_assignments WHERE generation_id='g1'").fetchone()[0])
        with self.assertRaises(sqlite3.OperationalError):db.execute("DELETE FROM generations")
        # Explicitly enable writes ONLY in this in-memory test fixture.
        db.execute("PRAGMA query_only=OFF")
        candidate=rows[0]
        sql,args=proposal_statement(candidate)
        db.execute("UPDATE gbr_catalogue_recording_assignments SET variant_key='edited' WHERE generation_id='g1'")
        self.assertEqual(db.execute(sql,args).fetchall(),[])
        db.execute("UPDATE gbr_catalogue_recording_assignments SET variant_key='variant1' WHERE generation_id='g1'")
        db.execute("UPDATE generation_artifacts SET sha256=? WHERE id='a1'",("b"*64,))
        self.assertEqual(db.execute(sql,args).fetchall(),[])
        db.execute("UPDATE generation_artifacts SET sha256=? WHERE id='a1'",(H,))
        self.assertEqual([tuple(x) for x in db.execute(sql,args)], [('g1','c1')])
        self.assertEqual(db.execute(sql,args).fetchall(),[])
        self.assertEqual(db.execute("SELECT variant_key FROM gbr_catalogue_recording_assignments WHERE generation_id='g1'").fetchone()[0],"variant1")
        sql,args=proposal_statement(rows[1])
        self.assertEqual([tuple(x) for x in db.execute(sql,args)], [('g2','c1')])
        self.assertIsNone(db.execute("SELECT variant_key FROM gbr_catalogue_recording_assignments WHERE generation_id='g2'").fetchone()[0])
        with self.assertRaises(ValueError):proposal_statement(rows[2])
        db.close()

if __name__=="__main__":unittest.main()
