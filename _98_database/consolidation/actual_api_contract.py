"""Focused real Studio API regressions without pytest.

Run only against an explicitly supplied isolated checkout with both proposed
patches already applied. Reuses existing project fixture and test bodies.
This is not an alternative implementation of pytest or the full Studio suite.
All databases and mocked buckets are fixture-only; external TCP blocked.
"""
import argparse,ast,ipaddress,pathlib,socket,sys,tempfile,types,traceback

# Block real outbound sockets; tests use SQLite/in-memory object storage/test clients.
old=socket.socket.connect
old_ex=socket.socket.connect_ex
def check(address):
    if isinstance(address,tuple):
        try: permitted=ipaddress.ip_address(address[0]).is_loopback
        except ValueError: permitted=address[0]=='localhost'
        if not permitted:raise OSError('External network disabled')
def local(self,address):
    check(address)
    return old(self,address)
def local_ex(self,address):
    check(address)
    return old_ex(self,address)
socket.socket.connect=local
socket.socket.connect_ex=local_ex
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--checkout",type=pathlib.Path,required=True)
root=p.parse_args().checkout.resolve()
if not (root/'_97_app/_gbr_cloud/consolidation_overlay.py').is_file():
    raise SystemExit("Expected isolated, patched checkout")
# Explicit focused set, never automatically expand to arbitrary tests.
SELECTED={
"test_cloud": set("""test_deferred_manual_work_never_starts_until_explicit_start
test_low_power_machine_is_advised_not_silently_used
test_cloud_priority_changes_the_next_claim_on_one_worker
test_heavy_work_reserves_fast_worker_and_reports_completed_attempts
test_diffusion_requires_reported_gpu_even_with_low_power_permission
test_simultaneous_claims_from_same_device_are_atomic
test_media_auth_ranges_and_revoked_device
test_pair_code_is_single_use_and_worker_cannot_pair_others
test_collaborator_only_sees_shared_takes_for_assigned_tracks
test_gpu_is_not_a_requirement_and_scratch_estimate_scales
test_native_media_refresh_retains_cloud_identity_and_artwork_notes
test_history_publication_requires_staff_and_a_current_saved_draft
test_cloud_roster_edits_are_private_and_preserve_existing_public_credits
test_worker_policy_applies_to_processing_claims""".split()),
"test_cloud_research_agent": set("""test_research_reads_d1_and_hides_private_aliases
test_worker_configuration_is_machine_scoped
test_research_pricing_inclusive_parents_and_incomplete_cost
test_pod_cost_rates
test_availability_preserves_saved_lyrics
test_playground_scope_and_seed_precision
test_playground_reads_unindexed_legacy_records_and_reports_missing_media
test_pending_publish_flag_promoted_only_after_complete_review
test_research_changes_only_projects_changed_pcm
test_lyric_arrivals_uses_source_time_and_excludes_guesses
test_caption_source_unknown_always_custom
test_research_release_dates_are_actual_publication_dates
test_writing_export_fields_history_and_disabled""".split())}

def load(name):
    path=root/'_97_app/_tests'/f'{name}.py'
    tree=ast.parse(path.read_text())
    # Keep the real fixture body/helpers and explicitly listed test bodies.
    # The fixture decorator is removed only to call it directly; asserts unchanged.
    for n in tree.body:
        if isinstance(n,ast.FunctionDef) and n.name=='cloud':
            n.decorator_list=[]
    tree.body=[n for n in tree.body if not (isinstance(n,ast.Import) and any(a.name=='pytest' for a in n.names)) 
               and not (isinstance(n,ast.FunctionDef) and n.name.startswith('test_') and n.name not in SELECTED[name])]
    mod=types.ModuleType(name);mod.__file__=str(path);sys.modules[name]=mod
    exec(compile(tree,str(path),'exec'),mod.__dict__)
    return mod,tree
tc,tree=load('test_cloud')
ra,rtree=load('test_cloud_research_agent')
passed=[];failed=[];skipped=[]
for mod,t in [(tc,tree),(ra,rtree)]:
    for n in t.body:
        if not isinstance(n,ast.FunctionDef) or not n.name.startswith('test_'):continue
        args=[p.arg for p in n.args.args]
        if n.decorator_list or set(args)-{'cloud','tmp_path'} or any(isinstance(x,ast.Name) and x.id=='pytest' for x in ast.walk(n)):
            raise RuntimeError(f"Selected test now needs pytest: {n.name}")
        with tempfile.TemporaryDirectory(prefix='gbr-api-fixture-') as d:
            gen=None
            try:
                kw={}
                if 'tmp_path'in args:kw['tmp_path']=pathlib.Path(d)
                if 'cloud'in args:
                    gen=tc.cloud(pathlib.Path(d));kw['cloud']=next(gen)
                getattr(mod,n.name)(**kw)
                passed.append(n.name);print('PASS',n.name,flush=True)
            except Exception as e:
                failed.append(n.name);print('FAIL',n.name,repr(e),flush=True);traceback.print_exc()
            finally:
                if gen:gen.close()
assert len(passed)+len(failed)==sum(map(len,SELECTED.values())), "Selected test missing"
print('Focused existing tests:',len(passed),'passed,',len(failed),'failed',flush=True)
if failed:raise SystemExit(f"Failed: {failed}")
sys.path.insert(0,str(root/'_98_database/consolidation'))
from build_release import stage_sql,activation_statements,rollback_statements,canonical
from cache_invalidation import statements as cache_statements
from _gbr_cloud.consolidation_overlay import MEMBERS_SQL,member_signature
from fastapi.testclient import TestClient
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
with tempfile.TemporaryDirectory(prefix='gbr-api-overlay-') as d:
    gen=tc.cloud(pathlib.Path(d))
    try:
        core,payload=next(gen);db=core.db
        members=tc.run(db.all(MEMBERS_SQL,('["audio"]',)))
        signature=member_signature(members)
        assert signature and signature[0][2]==payload['source']['sha256'],signature
        candidate={'audio_id':'audio','members':signature,'canonical':{'generation':'generation'},'gpu_name':'a40','gpu_provenance':'inferred_candidate','parameters':{}}
        db.connection.executescript(''.join(stage_sql('fixture', [('audio',canonical(candidate))])))
        for sql in cache_statements():db.connection.execute(sql)
        db.connection.commit()
        public=tc.Bucket()
        app=create_app(db,core.bucket,secret='fixture',password=password_hash('fixture-password'),public=public)
        with TestClient(app,base_url='https://studio.test',headers={'Origin':'https://studio.test'}) as owner:
            assert owner.post('/api/cloud/login',json={'password':'fixture-password'}).is_success
            def row():
                r=owner.get('/api/research');assert r.is_success,r.text
                return r.json()['generations'][0]
            before=row();assert before['gpu_name'] is None,before['gpu_name']
            tc.run(db.batch(activation_statements('fixture',1)))
            after=row();assert after['gpu_name']=='a40' and after['gpu_provenance']=='inferred_candidate'
            for field in ('generation_id','generation_ids','review_count','current_reviews','publishing_status','published','hidden'):
                assert after[field]==before[field],field
            tc.run(db.batch([("UPDATE gbr_cloud_projects SET source_sha256=? WHERE generation_id='generation'",("f"*64,))]))
            assert row()['gpu_name'] is None
            tc.run(db.batch([("UPDATE gbr_cloud_projects SET source_sha256=? WHERE generation_id='generation'",(payload['source']['sha256'],))]))
            assert row()['gpu_name']=='a40'
            tc.run(db.batch(rollback_statements('fixture')))
            assert row()['gpu_name'] is None
        print('PASS actual authenticated API stage/activate/hash drift/rollback',flush=True)
        print('Focused API contracts: 28 passed. Full pytest suite not implied.',flush=True)
    finally:gen.close()
