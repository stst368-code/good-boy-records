"""One-time vocal annotation migration, including approved lyric revisions."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'_04_preparation')]


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,default=ROOT/'_98_database/gbr.sqlite3')
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--repeat',action='store_true',help='Retry skipped/missing JSON after restoring files')
    args=parser.parse_args(argv)
    if not args.database.is_file():parser.error('Database not found')
    from _gbr_preparation.vocal_backfill import run
    print(json.dumps(run(args.database,ROOT,args.repeat,args.dry_run),indent=2))


if __name__=='__main__':main()
