import sqlite3
import unittest
from paired_registry_rehearsal import project, keyed, rehearse


class PairTests(unittest.TestCase):
    def test_all_presence_combinations(self):
        # Source-only, files-only after /unavailable, both; a second device.
        s = {("g","a"):("sha",12,"audio/flac","123"),
             ("g","b"):("sha",12,"audio/flac","123")}
        f = {("g","a"):(" [ ] ",), ("g","c"):("[]",)}
        a = {("g",):(None,None), ("other",):("","caption")}
        p = {("g",):("song",), ("third",):("song",)}
        with sqlite3.connect(":memory:") as target:
            r = project(s,f,a,p,target)
            self.assertEqual(r["source_and_files"]["both"],1)
            self.assertEqual(r["source_and_files"]["right_only"],1)
            self.assertEqual(r["assignments_and_parents"]["unified"],3)
            self.assertTrue(r["exact_roundtrip"])
            self.assertEqual(target.execute("SELECT files_json FROM source_presence WHERE device_id='a'").fetchone()[0]," [ ] ")

    def test_duplicate_and_null_identifiers_held(self):
        for rows in [(("g",1),("g",2)), ((None,1),)]:
            with self.assertRaises(ValueError):
                keyed(rows,1)

    def test_invalid_presence_payload_rejected(self):
        with sqlite3.connect(":memory:") as target, self.assertRaises(sqlite3.IntegrityError):
            project({("g","a"):(None,1,"audio/flac","1")},{},{},{},target)

    def test_snapshot_orphan_report_and_read_only(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
            CREATE TABLE generations(id TEXT); INSERT INTO generations VALUES('g');
            CREATE TABLE gbr_cloud_devices(id TEXT); INSERT INTO gbr_cloud_devices VALUES('d');
            CREATE TABLE catalogue_songs(song_id TEXT);
            CREATE TABLE gbr_recording_sources(generation_id,device_id,sha256,size_bytes,mime,mtime_ns);
            CREATE TABLE gbr_recording_files(generation_id,device_id,files_json);
            INSERT INTO gbr_recording_files VALUES('g','d','[]');
            CREATE TABLE gbr_catalogue_recording_assignments(generation_id,variant_key,caption_id);
            CREATE TABLE gbr_catalogue_recording_parents(generation_id,song_key);
            INSERT INTO gbr_catalogue_recording_parents VALUES('g','missing');
            """)
            r = rehearse(db)
            self.assertEqual(r["reference_holds"]["parent_song_missing"],1)
            self.assertEqual(r["source_and_files"]["right_only"],1)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM gbr_recording_files")


if __name__ == "__main__":
    unittest.main()
