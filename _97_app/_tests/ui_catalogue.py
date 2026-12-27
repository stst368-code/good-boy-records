import argparse,sys,tempfile,threading,socket,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'_97_app'),str(ROOT/'_97_app/_tests')]
from test_cloud import cloud,run,Bucket
from cloud_commands import build
from _gbr_cloud.api import create_app
from _gbr_cloud.auth import password_hash
from _gbr_cloud.hosted_inputs import save_input
from fastapi.responses import FileResponse,Response
import uvicorn
from playwright.sync_api import sync_playwright,expect
parser=argparse.ArgumentParser()
parser.add_argument('--browser',required=True)
args=parser.parse_args()
with tempfile.TemporaryDirectory() as tmp:
 path=Path(tmp);fixture=cloud.__wrapped__(path);core,payload=next(fixture)
 base=run(save_input(core,{'song_id':'123','variant_id':'1','title':'Original Song','lyrics':'Test','expected_revision':0},'simon'))
 alt=run(save_input(core,{'song_id':'123','variant_id':'2','title':'Original Song','lyrics':'Test 2','expected_revision':0},'simon'))
 run(core.db.batch([("INSERT INTO gbr_cloud_review_takes VALUES('generation','123',0,'2026-12-20')",())]))
 payload['yaml']['metadata']['caption']='Original caption'
 payload['yaml']['metadata']['variant_id']='1'
 payload['recording']['variant_id']='1'
 run(core.ingest(payload))
 public=build(path/'build')/'public'
 async def assets(p):
  f=(public/p).resolve()
  return FileResponse(f) if f.is_relative_to(public.resolve()) and f.is_file() else Response(status_code=404)
 app=create_app(core.db,core.bucket,secret='test',password=password_hash('ui-test-password-only'),assets=assets,public=Bucket())
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
 server=uvicorn.Server(uvicorn.Config(app,log_level='error',loop='asyncio'))
 thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
 while not server.started:time.sleep(.05)
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=args.browser,headless=True,args=['--no-sandbox'])
  page=browser.new_page(viewport={'width':1800,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  page.goto(f'http://127.0.0.1:{port}');page.locator('#loginPassword').fill('ui-test-password-only');page.locator('#loginForm button').click()
  page.locator('#cloudGenerationTab').click();page.locator('#generationStudio').click()
  expect(page.locator('#hostedTrackTable .generation-card')).to_have_count(2)
  page.locator('#hostedAllTracks').click();page.locator('#hostedAllCaptions').click()
  page.locator('[name=caption_mode]').select_option('random');page.locator('[name=random_roots]').fill('2');page.locator('[name=random_captions]').fill('2')
  expect(page.locator('#hostedPlanCount')).to_have_text('8 takes')
  card=page.locator('#hostedCaptionTable .generation-card').first
  assert 'Variant 1' not in card.inner_text()
  card.hover();expect(page.locator('.generation-caption-hover')).to_be_visible(timeout=8000)
  page.locator('#hostedPlanCount').hover();expect(page.locator('.generation-caption-hover')).to_have_count(0)
  top=page.locator('.generation-selectors').bounding_box();bottom=page.locator('.generation-bottom').bounding_box()
  assert top['y']+top['height']<=bottom['y']+1,(top,bottom)
  page.on('dialog',lambda d:d.accept())
  page.locator('#hostedQueueForm [type=submit]').click()
  expect(page.locator('#hostedQueueStatus')).to_contain_text('8 / 8 takes queued',timeout=30000)
  assert core.db.connection.execute('SELECT count(*) FROM generation_runs').fetchone()[0]==8
  groups=[dict(r) for r in core.db.connection.execute("SELECT variant_id,cluster,count(*) as n FROM generation_runs GROUP BY variant_id,cluster")]
  assert len(groups)==4 and all(g['n']==2 for g in groups),groups
  page.locator('#cloudLibraryTab').click();page.locator('#libExceptions').click()
  expect(page.locator('#exceptionRows .exception-row')).to_have_count(1)
  page.locator('#exceptionSelect').click()
  page.locator('#exceptionCaption').select_option(index=1)
  page.locator('#exceptionApply').click()
  expect(page.locator('#exceptionStatus')).to_contain_text('1 updated')
  page.locator('#libRecordings').click()
  page.locator('#libResults').get_by_role('button',name='Remix').first.click()
  expect(page.locator('#hostedRecordedSource')).to_be_visible()
  top=page.locator('.generation-selectors').bounding_box();bottom=page.locator('.generation-bottom').bounding_box()
  assert top['y']+top['height']<=bottom['y']+1,(top,bottom)
  page.locator('#cloudSettings').click()
  page.locator('[data-settings=storage]').click()
  expect(page.locator('#siteSummary')).to_contain_text('Registered storage')
  expect(page.locator('#siteCategories')).to_contain_text('Original audio')
  # Persistent page, mode and filter preferences are account-scoped.
  page.reload()
  expect(page.locator('#cloudSite')).to_be_visible()
  expect(page.locator('#siteSummary')).to_contain_text('Registered storage')
  page.locator('#cloudGenerationTab').click()
  expect(page.locator('#cloudGenerationStudio')).to_be_visible()
  page.locator('#hostedTrackSearch').fill('Original Song')
  page.locator('#hostedCaptionSort').select_option('old')
  page.locator('#hostedClearTracks').click()
  page.locator('#hostedTrackTable .generation-group-select').first.click()
  expect(page.locator('#hostedTrackTable .generation-card[aria-pressed=true]')).to_have_count(2)
  page.reload()
  expect(page.locator('#cloudGenerationStudio')).to_be_visible()
  expect(page.locator('#hostedTrackSearch')).to_have_value('Original Song')
  expect(page.locator('#hostedCaptionSort')).to_have_value('old')
  expect(page.locator('#hostedTrackTable .generation-card')).to_have_count(2)
  expect(page.locator('#hostedTrackTable .generation-card[aria-pressed=true]')).to_have_count(0)
  page.locator('#cloudWritingTab').click()
  page.locator('#writingLyricsTab').click()
  page.locator('#hostedWritingLibraryToggle').click()
  page.locator('#hostedWritingSearch').fill('Original Song')
  page.locator('#hostedShowDisabled').check()
  page.reload()
  expect(page.locator('#hostedWriting')).to_be_visible()
  expect(page.locator('#hostedWritingLibraryPane')).to_be_visible()
  expect(page.locator('#hostedWritingSearch')).to_have_value('Original Song')
  expect(page.locator('#hostedShowDisabled')).to_be_checked()
  page.locator('#cloudLibraryTab').click()
  page.locator('#libExceptions').click()
  page.locator('#exceptionSearch').fill('generation')
  page.reload()
  expect(page.locator('#libExceptionPage')).to_be_visible()
  expect(page.locator('#exceptionSearch')).to_have_value('generation')
  expect(page.locator('#exceptionRows input[type=checkbox]:checked')).to_have_count(0)
  assert not errors,errors
  print('Browser: lucky dip, caption hover, exceptions bulk apply and Remix layout passed')
  browser.close()
 server.should_exit=True;thread.join(5);fixture.close()
