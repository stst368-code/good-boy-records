import hashlib
import struct
import tempfile
from pathlib import Path
import unittest
from opus_equivalence import audit, fingerprint, ogg_crc

def page(serial,seq,flags,packet,granule=0):
    assert len(packet)<255
    b=bytearray(b"OggS\0"+bytes([flags])+struct.pack("<QIII",granule,serial,seq,0)+bytes([1,len(packet)])+packet)
    struct.pack_into("<I",b,22,ogg_crc(b))
    return bytes(b)

def stream(serial,packet=b"fixture-data",tag=b""):
    head=b"OpusHead"+bytes([1,1])+struct.pack("<HIhB",312,48000,0,0)
    tags=b"OpusTags"+struct.pack("<I",len(tag))+tag+struct.pack("<I",0)
    return page(serial,0,2,head)+page(serial,1,0,tags)+page(serial,2,4,packet,960)

class OggTests(unittest.TestCase):
    def test_serial_normalisation_preserves_every_other_byte(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); rows=[]
            for i,payload in enumerate((stream(1),stream(2),stream(3,b"other"),stream(4,tag=b"changed"))):
                name=f"{i}.opus";(root/name).write_bytes(payload)
                rows.append(dict(original_sha256="a"*64,object_sha256=hashlib.sha256(payload).hexdigest(),relative_path=name,size_bytes=len(payload)))
            result=audit(root,rows)
            self.assertEqual(len(result["candidate_groups"]),1)
            self.assertEqual(result["candidate_groups"][0]["object_sha256s"],sorted(r["object_sha256"] for r in rows[:2]))
            self.assertFalse(result["physical_deletion_authorised"])
    def test_bad_crc_wrong_hash_truncated_and_wrong_path_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"x.opus";good=stream(1)
            for bad in (good[:-1],good[:-1]+b"x",good+good):
                p.write_bytes(bad)
                with self.assertRaises(ValueError):fingerprint(p,hashlib.sha256(bad).hexdigest())
            p.write_bytes(good)
            with self.assertRaises(ValueError):fingerprint(p,"b"*64)
            r=audit(Path(folder),[dict(original_sha256="a"*64,object_sha256="b"*64,relative_path="../x.opus")])
            self.assertEqual(r["results"][0]["status"],"held")
