"""Library filtering must happen before pagination and detail hydration."""
import asyncio
import sqlite3

from test_cloud import Database
from _gbr_cloud.library_page import page

def test_library_keyset_filters_and_facets(tmp_path):
    db=Database(tmp_path/'pages.db')
    db.connection.execute("""CREATE TABLE t(generation_id TEXT,title TEXT,style TEXT,cluster TEXT,
        variant_key TEXT, publication_status TEXT,fully_rated INT,review_json TEXT,bookmarked INT,bookmark_reviewers TEXT,created_at TEXT,label_reviewers TEXT,modified_at TEXT,publish_pending INT)""")
    rating='{"audio_quality":4,"composition":4,"consistency":4,"realism":4}'
    for i in range(151):
        db.connection.execute('INSERT INTO t VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(
            str(i),f'Song {i:03}', 'Style','Rock' if i%2 else 'Jazz','1','selected' if i%3==0 else 'not_selected',i%2,rating if i%2 else None, i%2,'[]','2026-12-25','["Guest"]' if i==5 else '[]','2026-12-31' if i==1 else '2026-12-25',int(i==5)))
    db.connection.commit()
    sql='SELECT t.rowid cursor,t.* FROM t WHERE 1=1'
    params={'root':'Rock','bookmarks':'mine','min':'4','max':'5','unrated':'false','order':'title-desc','limit':'10','facets':'true'}
    async def check():
        first,token,facets=await page(db,sql,(),params)
        assert len(first)==10 and first[0]['generation_id']=='149'
        assert facets=={'roots':['Jazz','Rock'],'variants':['1']}
        seen=[r['generation_id'] for r in first]
        while token:
            rows,token,_=await page(db,sql,(),{**params,'page_cursor':token,'facets':'false'})
            seen.extend(r['generation_id'] for r in rows)
        assert seen==[str(i) for i in range(149,0,-2)]
        rows,token,_=await page(db,sql,(),{'search':'song 001','order':'new'})
        assert len(rows)==1 and rows[0]['generation_id']=='1' and token is None
        rows,token,_=await page(db,sql,(),{'status':'approved','limit':'2','order':'old'})
        assert len(rows)==2 and all(r['publication_status']=='selected' for r in rows) and token
        rows,_,_=await page(db,sql,(),{'status':'label'})
        assert [r['generation_id'] for r in rows]==['5']
        rows,token,_=await page(db,sql,(),{'order':'modified','limit':'1'})
        assert rows[0]['generation_id']=='1' and token
        rows,_,_=await page(db,sql,(),{'status':'pending','search':'song 005'})
        assert [r['generation_id'] for r in rows]==['5']
        rows,_,_=await page(db,sql,(),{'status':'pending','search':'does not match'})
        assert not rows
    asyncio.run(check())


def test_seed_caption_audit_is_read_only_and_names_official():
    from _gbr_cloud.hosted_writing import caption_catalogue_audit
    state={'captions':{},'bricks':[]}
    result=caption_catalogue_audit(state)
    assert result['official']==1000
    assert result['custom']>0
    assert 'British Brass Band' not in result['roots']
    assert not result['issues']
    assert state=={'captions':{},'bricks':[]}
