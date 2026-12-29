import sqlite3
import unittest
from representation_audit import analyse
H,I,O=[c*64 for c in "abc"]

class RepresentationAuditTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.executescript("""
        CREATE TABLE generations(id TEXT PRIMARY KEY);
        CREATE TABLE gbr_cloud_projects(generation_id TEXT PRIMARY KEY,source_sha256 TEXT,source_asset TEXT,manifest_key TEXT);
        CREATE TABLE gbr_cloud_assets(id TEXT PRIMARY KEY,generation_id TEXT,sha256 TEXT,kind TEXT);
        CREATE TABLE gbr_cloud_objects(sha256 TEXT PRIMARY KEY,size_bytes INTEGER);
        CREATE TABLE gbr_recording_archives(generation_id TEXT PRIMARY KEY,original_sha256 TEXT,object_sha256 TEXT,encoding TEXT,original_size INTEGER,manifest_key TEXT);
        CREATE TABLE gbr_recording_opus(generation_id TEXT PRIMARY KEY,original_sha256 TEXT,object_sha256 TEXT,manifest_key TEXT);
        CREATE TABLE gbr_recording_sources(generation_id TEXT,device_id TEXT,sha256 TEXT,size_bytes INTEGER);
        CREATE TABLE generation_sources(id INTEGER,generation_id TEXT,media_id INTEGER);
        CREATE TABLE media_files(id INTEGER,sha256 TEXT,size INTEGER,storage_state TEXT);
        INSERT INTO generations VALUES('g1'),('g2'),('g3');
        """)
        self.db.executemany("INSERT INTO gbr_cloud_objects VALUES(?,10)",[(H,),(I,),(O,)])
        self.db.execute("INSERT INTO gbr_cloud_assets VALUES('asset','g1',?,'source_audio')",(H,))
        self.db.executemany("INSERT INTO gbr_cloud_projects VALUES(?,?,?,?)",[("g1",H,"asset","m"),("g2",I,"asset","m")])
        self.db.execute("INSERT INTO gbr_recording_opus VALUES('g1',?,?,'m')",(I,O))
        self.db.execute("INSERT INTO gbr_recording_archives VALUES('g3',?,?,'original',10,'m')",(H,I))
        self.db.execute("INSERT INTO gbr_recording_sources VALUES('g1','device',?,10)",(H,))
    def tearDown(self):self.db.close()
    def test_retains_every_registration_and_holds_mismatch(self):
        r=analyse(self.db)
        self.assertEqual(r["registrations"],dict(project=2,asset=1,archive=1,opus=1))
        self.assertEqual(r["legacy_direct_cloud_generations"],3)
        self.assertEqual(r["strict_direct_cloud_generations"],1)
        self.assertEqual(r["legacy_only_hold_generation_ids"],["g2","g3"])
        self.assertEqual(r["conflicting_original_generation_ids"],["g1"])
        self.assertEqual(r["local_presence"],{"device":1})
        self.assertFalse(r["retirement_authorised"])
        with self.assertRaises(sqlite3.OperationalError):self.db.execute("DELETE FROM generations")
