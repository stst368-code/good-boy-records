import asyncio
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
for directory in [ROOT,ROOT/'_97_app',ROOT/'_04_preparation']:
    sys.path.insert(0,str(directory))
from _gbr_cloud.core import CloudStudio


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
          CREATE TABLE generation_runs(id,status);
          CREATE TABLE gbr_cloud_generation_batches(id,created);
          CREATE TABLE gbr_cloud_generation_queue(run_id,batch_id,ordinal,priority,lease_until);
          CREATE TABLE processing_tasks(id,status);
          CREATE TABLE gbr_cloud_dispatch(task_id,request_json,worker_id);
          INSERT INTO gbr_cloud_generation_batches VALUES('one',1),('two',2);
          INSERT INTO gbr_cloud_generation_queue VALUES('a','one',0,0,NULL),('b','one',1,0,NULL),
            ('c','two',0,0,NULL),('urgent','two',1,2,NULL),('busy','two',2,0,1e12);
          INSERT INTO generation_runs SELECT run_id,'queued' FROM gbr_cloud_generation_queue;
          INSERT INTO processing_tasks VALUES('x','waiting'),('y','waiting'),('z','running');
          INSERT INTO gbr_cloud_dispatch SELECT id,'{"duration":42}',NULL FROM processing_tasks;
        """)
        schema=(ROOT/'_97_app/_gbr_cloud/schema.sql').read_text()
        self.db.execute(schema[schema.index('CREATE TABLE IF NOT EXISTS gbr_cloud_job_slots'):].split(';')[0])

    async def batch(self,statements):
        with self.db:
            for sql,args in statements:self.db.execute(sql,args)

    def act(self,**data):
        asyncio.run(CloudStudio(self,None).reorder(data))

    def slots(self):
        return dict(self.db.execute("SELECT job,position FROM gbr_cloud_job_slots"))

    def test_selection(self):
        for expected in [{'a':2,'c':1},{'a':1,'c':2}]:
            self.act(action='shuffle',ids=['a','c','busy','urgent'])
            self.assertEqual(self.slots(),expected)
        with self.assertRaises(ValueError):self.act(action='shuffle',ids=['b'])

    def test_all_and_priority(self):
        self.act(action='shuffle',all=True,ids=[])
        self.assertEqual(set(self.slots()),set('abcxy'))
        self.assertEqual(self.slots()['x'],2)
        self.act(action='priority',ids=['a','busy','x','z'],priority=1)
        self.assertEqual(list(self.db.execute("SELECT run_id FROM gbr_cloud_generation_queue WHERE priority=1")),[('a',)])
        self.assertEqual(list(self.db.execute("SELECT task_id,json_extract(request_json,'$.duration') FROM gbr_cloud_dispatch WHERE json_extract(request_json,'$.priority')=1")),[('x',42)])
        with self.assertRaises(ValueError):self.act(action='priority',ids=[],priority=1)
        with self.assertRaises(ValueError):self.act(action='priority',ids=['b'],priority=99)


if __name__=='__main__':unittest.main()
