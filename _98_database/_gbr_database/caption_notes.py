"""Human notes are keyed by the caption asset and its exact text revision."""


def notes(db):
    if not db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='caption_version_notes'"):
        return {}
    return {(row['caption_id'], row['revision_id']): row['note']
            for row in db.all('SELECT caption_id,revision_id,note FROM caption_version_notes')}


def save(db, caption_id, revision_id, note, expected):
    with db.transaction() as connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS caption_version_notes (
            caption_id TEXT NOT NULL,revision_id TEXT NOT NULL,note TEXT NOT NULL,
            PRIMARY KEY(caption_id,revision_id))''')
        values=(caption_id,revision_id)
        row=connection.execute('SELECT note FROM caption_version_notes WHERE caption_id=? AND revision_id=?',values).fetchone()
        if (row[0] if row else '')!=expected:
            return False
        if note:
            connection.execute('''INSERT INTO caption_version_notes VALUES(?,?,?)
                ON CONFLICT(caption_id,revision_id) DO UPDATE SET note=excluded.note''',(*values,note))
        else:
            connection.execute('DELETE FROM caption_version_notes WHERE caption_id=? AND revision_id=?',values)
        return True
