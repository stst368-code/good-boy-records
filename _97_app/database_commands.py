"""Database care through the normal GBR launcher, with its existing process lock."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main(command, arguments):
    parser = argparse.ArgumentParser(description={
        'inspect-database': 'Read-only size and history audit. Never exports actual record contents.',
        'repair-database': 'Back up, preserve and compact oversized maintenance history. Stop GBR and close DbVisualizer first.',
        'prepare-d1': 'Build a verified private D1/R2 package from a snapshot. Does not upload or change the operational database.',
        'verify-d1': 'Verify a completed private D1 import package and every archived payload.'}[command])
    parser.add_argument('--database', type=Path, default=ROOT / '_98_database/gbr.sqlite3')
    if command in {'prepare-d1', 'verify-d1'}:
        parser.add_argument('--output', type=Path, required=command == 'verify-d1')
    args = parser.parse_args(arguments)
    for path in (ROOT / '_98_database', ROOT / '_03_review/_generation_review'):
        sys.path.insert(0, str(path))
    from _gbr_database.maintenance import inspect_database, repair_database, timestamp
    from _gbr_database.d1_export import prepare_d1, verify_package
    def progress(message):
        print(message, file=sys.stderr, flush=True)
    if command == 'inspect-database':
        result = inspect_database(args.database)
    elif command == 'verify-d1':
        result = verify_package(args.output, progress)
    else:
        from _review.__main__ import ProcessLock
        database = args.database.resolve(strict=True)
        lock = ProcessLock(database.with_name(database.name + '.lock'))
        try:
            if command == 'repair-database':
                result = repair_database(database, progress)
            else:
                output = args.output or database.parent / '_exports' / ('d1-' + timestamp())
                result = prepare_d1(database, output, progress)
                print('Package: ' + str(output.resolve()), file=sys.stderr, flush=True)
        finally:
            lock.close()
    # Summarise the manifest without printing hundreds of object references.
    summary = {k: v for k, v in result.items() if k not in {'objects', 'reconciliation', 'archived'}}
    for key in ('objects', 'reconciliation', 'archived'):
        if key in result:
            summary[key + '_count'] = len(result[key])
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0
