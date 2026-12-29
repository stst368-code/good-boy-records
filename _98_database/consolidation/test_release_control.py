import sqlite3
import unittest
from release_control import TRIGGER_SQL, transition

class ReleaseControlTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.executescript("""
          CREATE TABLE gbr_research_changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,audio_id TEXT NOT NULL UNIQUE);
          CREATE TABLE gbr_cloud_consolidation_releases(release_id TEXT PRIMARY KEY,row_count INTEGER NOT NULL,active INTEGER NOT NULL);
          CREATE UNIQUE INDEX one_active ON gbr_cloud_consolidation_releases(active) WHERE active=1;
          CREATE TABLE gbr_cloud_consolidation_rows(release_id TEXT,audio_id TEXT,PRIMARY KEY(release_id,audio_id));
        """)
        self.release="a"*64
        self.other="b"*64
        self.db.executemany("INSERT INTO gbr_cloud_consolidation_releases VALUES(?,1,0)",[(self.release,),(self.other,)])
        self.db.executemany("INSERT INTO gbr_cloud_consolidation_rows VALUES(?,'audio')",[(self.release,),(self.other,)])
        self.db.execute(TRIGGER_SQL)
        self.db.commit()
    def tearDown(self): self.db.close()
    def seq(self):
        return self.db.execute("SELECT coalesce(max(seq),0) FROM gbr_research_changes WHERE audio_id='*'").fetchone()[0]
    def run_transition(self,*a,**kw):
        sql,params=transition(*a,**kw)
        return self.db.execute(sql,params).fetchall()
    def test_activate_rollback_repeat_wrong_count_and_other_release(self):
        self.assertEqual(self.run_transition(self.release,2),[])
        self.assertEqual(self.seq(),0)
        self.assertEqual(self.run_transition(self.release,1),[(1,1)])
        seq=self.seq();self.assertGreater(seq,0)
        self.assertEqual(self.run_transition(self.release,1),[])
        self.assertEqual(self.run_transition(self.other,1),[])
        self.assertEqual(self.seq(),seq)
        self.assertEqual(self.run_transition(self.release,activate=False),[(0,1)])
        self.assertGreater(self.seq(),seq)
        seq=self.seq()
        self.assertEqual(self.run_transition(self.release,activate=False),[])
        self.assertEqual(self.seq(),seq)
        self.assertEqual(self.run_transition(self.other,1),[(1,1)])
    def test_transaction_rollback(self):
        self.db.execute("BEGIN")
        self.run_transition(self.release,1)
        self.assertGreater(self.seq(),0)
        self.db.rollback()
        self.assertEqual(self.seq(),0)
        self.assertEqual(self.db.execute("SELECT sum(active) FROM gbr_cloud_consolidation_releases").fetchone(),(0,))
    def test_invalid_arguments(self):
        for digest,rows in (("bad",1), (self.release,0),(self.release,True)):
            with self.assertRaises(ValueError): transition(digest,rows)
