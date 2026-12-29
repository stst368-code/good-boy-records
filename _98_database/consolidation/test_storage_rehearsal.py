import unittest
from storage_rehearsal import analyse
A,B,C,D,E=[c*64 for c in "abcde"]

class StorageAuditTests(unittest.TestCase):
    def test_distinct_groups_and_shared_object_holds(self):
        obj=[dict(sha=x,key=x,size_bytes=10) for x in (A,B,C)]
        op=[dict(sha=D,object_sha256=x) for x in (A,B,B)]
        r,g=analyse(obj,op,[dict(sha=A,kind=k) for k in ("archived","consolidated")],
                    [dict(sha=A)],[dict(sha=A)])
        self.assertEqual(r["opus"]["distinct_objects"],2)
        self.assertEqual(r["opus"]["hypothetical_gross_extra_bytes_min"],10)
        self.assertEqual(r["opus"]["recoverable_bytes_verified"],0)
        self.assertEqual(r["media"]["sha_with_archived_and_consolidated_state"],1)
        self.assertEqual(r["references"]["asset_artifact_sha_overlap"],1)
        self.assertTrue(g[0]["same_registered_size"])
        r,g=analyse(obj,op+[dict(sha=E,object_sha256=B)],[],[],[])
        self.assertEqual(r["opus"]["objects_shared_across_originals"],1)
        self.assertFalse(g[0]["registry_complete_exclusive"])
        self.assertIsNone(g[0]["hypothetical_extra_bytes_min"])
    def test_missing_and_invalid_objects_hold(self):
        r,g=analyse([dict(sha=A,key=A,size_bytes=2)],
                    [dict(sha=D,object_sha256=x) for x in (A,B,"bad")],[],[],[])
        self.assertEqual(r["opus"]["unregistered_objects"],1)
        self.assertEqual(r["opus"]["invalid_rows"],1)
        self.assertFalse(g[0]["registry_complete_exclusive"])
