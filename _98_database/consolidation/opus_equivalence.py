"""Conservative local Ogg/Opus equivalence audit. No cloud access or deletion.

Two independently verified files qualify only if every byte, except the Ogg
logical stream serial and corresponding CRC, matches after normalisation.
This deliberately holds re-encoded, re-paginated or differently tagged files.
No decoding, audio rewriting, R2 calls or production database access.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import struct
from storage_rehearsal import exact_hash

def _crc_table():
    result=[]
    for n in range(256):
        crc=n<<24
        for _ in range(8):
            crc=((crc<<1)^0x04c11db7 if crc&0x80000000 else crc<<1)&0xffffffff
        result.append(crc)
    return result

CRC_TABLE=_crc_table()

def ogg_crc(data):
    crc=0
    for b in data:crc=((crc<<8)&0xffffffff)^CRC_TABLE[((crc>>24)&255)^b]
    return crc

def read_exact(f,n):
    data=f.read(n)
    if len(data)!=n:raise ValueError("Truncated Ogg page")
    return data

def fingerprint(path, expected_sha, expected_size=None):
    if not exact_hash(expected_sha):raise ValueError("Invalid expected object digest")
    if expected_size is not None and (type(expected_size) is not int or expected_size<0):
        raise ValueError("Invalid expected object size")
    raw=hashlib.sha256();normal=hashlib.sha256()
    stream=None;seq=0;count=0;ended=False;packet_count=0;pending=False;prefix=b""
    total=0
    with path.open("rb") as f:
        while True:
            header=f.read(27)
            if not header:break
            if ended or len(header)!=27 or header[:5]!=b"OggS\x00":
                raise ValueError("Unsupported, chained, trailing, or truncated Ogg stream")
            flags=header[5];serial,sequence,checksum=struct.unpack_from("<III",header,14)
            if flags&~7 or bool(flags&1)!=pending:
                raise ValueError("Invalid Ogg continuation/flags")
            if stream is None:
                if not flags&2 or sequence!=0:raise ValueError("Missing first Ogg page")
                stream=serial
            elif flags&2 or stream!=serial:raise ValueError("Multiple logical streams")
            if sequence!=seq:raise ValueError("Nonconsecutive Ogg page sequence")
            lacing=read_exact(f,header[26]);body=read_exact(f,sum(lacing))
            page=bytearray(header+lacing+body);raw.update(page);total+=len(page)
            if expected_size is not None and total>expected_size:raise ValueError("Size mismatch")
            page[22:26]=b"\0"*4
            if ogg_crc(page)!=checksum:raise ValueError("Ogg CRC mismatch")
            # Header serial and checksum are the only fields excluded.
            page[14:18]=b"\0"*4
            normal.update(page)
            offset=0
            for piece in lacing:
                if packet_count<2 and len(prefix)<19:
                    prefix+=(body[offset:offset+piece])[:19-len(prefix)]
                offset+=piece
                pending=piece==255
                if not pending:
                    if packet_count==0 and (len(prefix)<19 or prefix[:8]!=b"OpusHead" or not prefix[9]):
                        raise ValueError("Missing valid Opus identification header")
                    if packet_count==1 and (len(prefix)<16 or prefix[:8]!=b"OpusTags"):
                        raise ValueError("Missing Opus comments header")
                    packet_count+=1;prefix=b""
            if flags&4:
                if pending:raise ValueError("Unterminated packet at EOS")
                ended=True
            count+=1;seq=(seq+1)&0xffffffff
    if not ended or packet_count<3:raise ValueError("Incomplete Opus stream")
    if raw.hexdigest()!=expected_sha:raise ValueError("Object SHA-256 mismatch")
    if expected_size is not None and total!=expected_size:raise ValueError("Size mismatch")
    return {"normalised_sha256":normal.hexdigest(),"bytes":total,"pages":count,"packets":packet_count}

def audit(root, rows):
    root=root.resolve(strict=True);groups=defaultdict(set);results=[];seen=set()
    for r in rows:
        orig,obj=r.get("original_sha256"),r.get("object_sha256")
        key=(orig,obj)
        if key in seen:raise ValueError("Duplicate original/object manifest membership")
        seen.add(key)
        result={"original_sha256":orig,"object_sha256":obj,"status":"held"}
        try:
            if not exact_hash(orig) or not exact_hash(obj):raise ValueError("Invalid identity digest")
            path=(root/r["relative_path"]).resolve(strict=True)
            if Path(r["relative_path"]).is_absolute() or not path.is_relative_to(root) or not path.is_file():
                raise ValueError("Path outside explicitly supplied root")
            result.update(fingerprint(path,obj,r.get("size_bytes")))
            result["status"]="verified_local_container"
            groups[(orig,result["normalised_sha256"])].add(obj)
        except (OSError,ValueError,TypeError,KeyError) as e:
            result["reason"]=str(e)
        results.append(result)
    candidates=[{"original_sha256":o,"normalised_sha256":h,"object_sha256s":sorted(objs),
                 "status":"serial_crc_only_equivalence_candidate_reference_review_required"}
                for (o,h),objs in sorted(groups.items()) if len(objs)>1]
    return {"results":results,"candidate_groups":candidates,"physical_deletion_authorised":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True,help="Explicit local evidence root")
    p.add_argument("--manifest",type=Path,required=True,help="Private JSONL: original_sha256, object_sha256, relative_path, optional size_bytes")
    p.add_argument("--output",type=Path,required=True,help="New private JSON report")
    a=p.parse_args()
    with a.manifest.open(encoding="utf-8") as f:rows=[json.loads(x) for x in f if x.strip()]
    report=audit(a.root,rows)
    with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,indent=2);f.write("\n")
    print(json.dumps({"checked":len(rows),"verified":sum(r["status"]=="verified_local_container" for r in report["results"]),
                      "equivalence_groups":len(report["candidate_groups"]),"physical_deletion_authorised":False}))

if __name__=="__main__":main()
