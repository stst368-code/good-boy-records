"""Offline schema and literal source dependency inventory; no cloud access.

SQL table definitions from a trusted schema export are loaded in memory.
Literal references are leads, not proof of runtime coverage or safe removal.
The optional full snapshot is not required for this schema-only inventory.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sqlite3

SOURCE_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".sql", ".ps1", ".sh"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "consolidation"}


def inspect_schema(definitions):
    with sqlite3.connect(":memory:") as db:
        names = []
        for item in definitions:
            name, sql = item["name"], item["sql"]
            if name.startswith(("sqlite_", "_cf_")):
                continue
            if not isinstance(sql, str) or "TRUNCATED" in sql or not re.match(
                    r"\s*CREATE\s+TABLE\b",sql,re.I):
                raise ValueError("Incomplete/non-table schema entry: "+name)
            # Single statement only. This connection has no other databases.
            db.execute(sql)
            names.append(name)
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
                  if not r[0].startswith("sqlite_")}
        if tables != set(names) or len(names) != len(tables):
            raise ValueError("Schema names do not match created tables")
        outgoing, incoming = defaultdict(list), defaultdict(list)
        primary = {}
        for name in sorted(tables):
            quoted = '"' + name.replace('"','""') + '"'
            primary[name] = [r[1] for r in sorted(db.execute("PRAGMA table_info("+quoted+")"),
                                                 key=lambda r:r[5]) if r[5]]
            for fk in db.execute("PRAGMA foreign_key_list("+quoted+")"):
                _,_,dest,source_col,dest_col,on_update,on_delete,_ = fk
                edge = {"table":name,"column":source_col,"target":dest,
                        "target_column":dest_col,"on_update":on_update,"on_delete":on_delete}
                outgoing[name].append(edge)
                incoming[dest].append(edge)
        return primary, outgoing, incoming


def audit(definitions, root):
    primary, outgoing, incoming = inspect_schema(definitions)
    names = sorted(primary, key=lambda v:(-len(v),v))
    pattern = re.compile(r"(?<![\w])(?:"+"|".join(map(re.escape,names))+r")(?![\w])", re.I)
    by_lower = {n.lower():n for n in names}
    hits = defaultdict(lambda:defaultdict(set))
    read_files = 0
    for f in sorted(root.rglob("*")):
        relative = f.relative_to(root)
        if not f.is_file() or f.is_symlink() or f.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if any(p in SKIP_DIRS or p.startswith(".") for p in relative.parts):
            continue
        kind = "test" if any(p in {"tests","_tests"} or p.startswith("test_") for p in relative.parts) else "source"
        with f.open(encoding="utf-8",errors="strict") as stream:
            for line_num,line in enumerate(stream,1):
                for match in pattern.finditer(line):
                    hits[by_lower[match.group().lower()]][(kind,str(relative))].add(line_num)
        read_files += 1
    table_rows = []
    for name in sorted(names):
        references = [{"kind":k,"path":p,"lines":sorted(ls)}
                      for (k,p),ls in sorted(hits[name].items())]
        table_rows.append({"table":name,"primary_key":primary[name],
                           "declared_outgoing_fk_columns":outgoing[name],
                           "declared_incoming_fk_columns":incoming[name],
                           "literal_references":references})
    return {"table_count":len(table_rows),"source_files_scanned":read_files,
            "declared_fk_columns":sum(len(v) for v in outgoing.values()),
            "dangling_fk_targets":sorted(set(incoming)-set(names)),
            "tables_without_literal_non_test_reference":sum(not any(
                r["kind"]=="source" for r in t["literal_references"]) for t in table_rows),
            "tables":table_rows,
            "safe_to_remove":False,
            "limitations":"Literal matches can include comments, schema definitions, and variable names; dynamic SQL, external clients, live triggers/views, JSON and object manifests require separate checks."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--table-schema",type=Path,required=True)
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a = p.parse_args()
    with a.table_schema.open(encoding="utf-8") as fh:
        schema = json.load(fh)
    result = audit(schema,a.checkout.resolve(strict=True))
    with a.output.open("x",encoding="utf-8") as fh:
        json.dump(result,fh,indent=2)
        fh.write("\n")


if __name__ == "__main__":
    main()
