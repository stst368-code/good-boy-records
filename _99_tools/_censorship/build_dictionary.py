"""Reproducible import of reviewed literals; never installs upstream matchers.
Run: python _99_tools/_censorship/build_dictionary.py --sources /path/to/clones
Source commit IDs and input hashes are written into the resulting manifest.
"""
from pathlib import Path
import argparse,ast,csv,hashlib,json,re,subprocess,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from _gbr_censorship import entry,normalise,statistics

p=argparse.ArgumentParser();p.add_argument('--sources',type=Path,required=True);args=p.parse_args()
curated=json.loads((Path(__file__).with_name('curated.json')).read_text())
entries={};sources=[]
neutral=set('a an the of to with is in and or i you he she it we they as at be was are were been his her my your our their me us them all this that'.split())|set('scunthorpe class assistance cocktail skill gay lesbian bisexual transgender homosexual heterosexual black white african jew jewish christian muslim asian arab indian chinese mexican'.split())
corporate_only=set('drunk bladdered wasted hammered plastered trolleyed sloshed sozzled legless steaming mullered tanked trousered blotto smashed paralytic pickled spannered leathered blootered banjaxed hungover death gun knife cancer alcohol beer wine vodka whiskey whisky rum gin pub hangover overdose suicide violence blood dead kill sex naked breast breasts butt kill murder abortion homosexual'.split())

def add(term,source,category='profanity',severity=None,ambiguous=False,modes=None,notes=''):
    normal=normalise(term)
    if not normal or len(normal.split())>12 or len(term)>200:return
    enabled=normal not in neutral
    modes=modes or (['corporate'] if normal in corporate_only or ambiguous else ['profanity','corporate'])
    if not enabled:notes='Disabled by default: neutral identity, place name or ordinary clean word. '+notes
    item=entry(dict(term=term,enabled=enabled,categories=[category],severity=severity,ambiguous=ambiguous,modes=modes,sources=[source],notes=notes))
    previous=entries.get(normal)
    if previous:
        previous['sources'].append(source) if source not in previous['sources'] else None
        previous['categories']=sorted(set(previous['categories']+[category]));previous['ambiguous']|=ambiguous
        if severity is not None:previous['severity']=max(previous['severity'] or 0,severity)
        # Independent corroboration can add a mode; curated classifications below win.
        previous['modes']=sorted(set(previous['modes']+item['modes']))
        if notes and notes not in previous['notes']:previous['notes']=(previous['notes']+' '+notes).strip()[:2000]
    else:entries[normal]=item


def source(key,repo,filename,licence):
    folder=args.sources/key;raw=(folder/filename).read_bytes();commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=folder,text=True).strip()
    sources.append(dict(id=key,url=repo,commit=commit,file=filename,sha256=hashlib.sha256(raw).hexdigest(),licence=licence,status='imported',notes='English literal entries only; no upstream substring matching.'))
    if licence=='MIT':sources[-1]['notice']=Path(__file__).with_name('_licenses').joinpath(key+'.txt').read_text()
    else:
        sources[-1]['notice']='Contains public sector information licensed under the Open Government Licence v3.0. Source: Peter Wells, UK attitudes to offensive language and gestures data, based on Ofcom/Ipsos MORI 2016 research. Historical ratings are contextual and are not current broadcast guidance.'
        sources[-1]['licence_url']='https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'
    return raw.decode('utf-8-sig')

text=source('cuss','https://github.com/words/cuss','index.js','MIT')
for line in text.splitlines():
    match=re.fullmatch(r'\s*(.+?):\s*([012]),?\s*',line)
    if not match:continue
    raw=match[1];term=ast.literal_eval(raw) if raw[0] in '\"\'' else raw;certainty=int(match[2])
    add(term,{'id':'cuss','term':term,'sureness':certainty},ambiguous=certainty<2,modes=['corporate'] if certainty<2 else None,notes='Cuss sureness is contextual confidence, not severity.')
    if certainty==0:entries[normalise(term)]['enabled']=False;entries[normalise(term)]['notes']+=' Cuss rates this as clean; disabled pending review.'

text=source('surge','https://github.com/mod-tc/profanity','profanity_en.csv','MIT')
for row in csv.DictReader(text.splitlines()):
    tags=[row.get('category_'+str(i),'') for i in range(1,4)];joined=' '.join(tags)
    category='discriminatory' if any(x in joined for x in ['racial','religious','gender']) else 'sexual' if 'sexual' in joined else 'vulgar-slang'
    rating=float(row['severity_rating']) if row.get('severity_rating') else None
    sev=min(4,max(1,round(1+rating))) if rating is not None else None
    add(row['text'],{'id':'surge','term':row['text'],'rating':rating,'rating_scale':'0–3; mean of five raters','categories':tags},category,sev,rating is not None and rating<1)

text=source('profanity-list','https://github.com/dsojevic/profanity-list','en.json','MIT')
for row in json.loads(text):
    for literal in row['match'].split('|'):
        literal=literal.replace('*','')
        category='discriminatory' if 'racial' in row.get('tags',[]) else 'sexual' if 'sexual' in row.get('tags',[]) else 'profanity'
        add(literal,{'id':'profanity-list','term':literal,'severity':row['severity'],'tags':row.get('tags',[]),'allow_partial':row.get('allow_partial',True)},category,row['severity'],row.get('allow_partial') is False,notes='Source severity may be provisional. Repeat markers reduced to explicit literals; substring rules are not imported.')

text=source('uk','https://peterkwells.github.io/uk-attitudes-to-offensive-language-and-gestures-data/','data/list-of-swearwords-and-offensive-gestures.csv','OGL-UK-3.0')
for row in csv.DictReader(text.splitlines()):
    if 'gesture' in row.get('Grouping','').lower():continue
    rating=row['Level of offensiveness'];severity=next((n for word,n in [('strongest',4),('stronger',3),('medium',2),('milder',1)] if word in rating.lower()),None)
    category='discriminatory' if any(w in row['Grouping'].lower() for w in ['rac','sexuality','disab','relig']) else 'profanity'
    for term in [row['Word'],*re.split(r'[,;/]',row['Alternative spellings'])]:
        if term.strip():add(term.strip(),{'id':'uk','term':term.strip(),'rating':rating,'date':row['Classification date'],'context':row['Acceptability']},category,severity,True,notes='Historical 2016 UK research; contextual rating, not current broadcast guidance.')

# Preserve existing operator choices and add independently authored UK terms.
for term in curated['words']+['pissed','shitfaced','shit-faced','shit faced','rat-arsed','ratarsed','rat arsed','rat-assed','shag','shags','shagged','shagging','bollocksed','fuck-faced','arseholed','arseholes','pisshead','pissheads','piss-up','pissed up','shitfacedness']:
    add(term,{'id':'gbr','term':term},'profanity',2,modes=['profanity','corporate'])
    item=entries[normalise(term)];item['enabled']=True;item['modes']=['corporate','profanity']
uk_drinking='drunk drunken drunkenly drunkard drunkards drinking drinks booze boozed boozing boozy boozers bladdered wasted hammered plastered trolleyed trollied sloshed sozzled legless steaming mullered tanked trousered blotto smashed paralytic pickled spannered leathered blootered banjaxed hungover hung-over tipsy squiffy merry inebriated intoxicated intoxication intoxicate intoxicates befuddled pie-eyed pieeyed ratty ratted battered wrecked blitzed toasted trashed tiddly oiled well-oiled sauced lubricated lashed lash half-cut halfcut fuddled stocious stotious bevvied bevvied-up langered langers fluthered jarred banjoed tankered trouserless swaying woozy wobbly plastering hungovers hangover hangovers beer beers ale ales lager lagers cider ciders stout whisky whiskey vodka tequila gin rum absinthe brandy cocktail cocktails tipple tipples tippling pint pints pub pubs boozing bender benders binge binged bingeing blacked-out blackout blackouts teetotal chunder chundered chundering vomit vomited vomiting'.split()
for term in curated['corporate']['words']+curated['corporate']['phrases']+uk_drinking+['three sheets to the wind','off my face','off your face','off his face','off her face','out of my tree','out of your tree','under the table','under the influence','one over the eight','one too many','worse for wear','tired and emotional','on the lash','on the piss','hair of the dog','blind drunk','falling down drunk','drink like a fish','Dutch courage','liquid lunch','last orders','happy hour','beer goggles','pub crawl','pub crawling','binge drinking','bottoms up','full of beans','horizontal refreshment','sleep together']:
    # Shitfaced etc remain profane even though the comedy mode also covers them.
    add(term,{'id':'gbr','term':term},'intoxication' if term in uk_drinking or term in ['three sheets to the wind','on the lash','under the influence'] else 'workplace',1,True,modes=['corporate'])
    item=entries[normalise(term)];item['enabled']=True
    if normalise(term) in corporate_only or term in uk_drinking:item['modes']=['corporate']
# A cocktail is an innocent whole word, not an obscenity. Corporate can still
# target an explicit phrase such as "drinking cocktails" without matching it.
for term in neutral:
    if term in entries:entries[term]['enabled']=False
# Explicit subject tags; source-derived tags and ratings are also retained.
subjects={
 'alcohol':'beer beers ale ales lager lagers cider ciders stout whisky whiskey vodka tequila gin rum absinthe brandy alcohol alcoholic alcoholism booze boozing boozy pint pints pub pubs tipple tipples',
 'weapons':'gun guns handgun handguns rifle rifles pistol pistols knife knives weapon weapons firearm firearms shotgun shotguns bullet bullets grenade grenades bomb bombs',
 'violence':'kill kills killing killed murder murdered murders murdering blood bloody bleed bleeding stab stabbed stabbing punch punches punching fight fighting violence violent abuse abused abusive',
 'death':'death deaths dead dying die dies died corpse corpses funeral funerals suicide suicidal',
 'illness':'cancer cancers illness disease diseases sick sickness depression depressed mental breakdown',
 'drugs':'drug drugs cocaine heroin cannabis marijuana ecstasy ketamine crack meth methamphetamine weed stoned overdose overdosed',
 'crime':'crime crimes criminal criminals theft steal steals stolen stealing robbery robber prison jail fraud scam scams',
 'threats':['kill yourself','drop dead','go to hell','i will kill you'],
 'insults':'idiot idiots moron morons stupid dumb imbecile loser losers wanker wankers twat twats tosser tossers',
 'bodily-functions':'piss pissed pissing shit shits shitting fart farts farting vomit vomiting puke puking chunder chundering',
}
for category,terms in subjects.items():
    for term in terms.split() if isinstance(terms,str) else terms:
        normal=normalise(term)
        if normal in entries:entries[normal]['categories']=sorted(set(entries[normal]['categories']+[category]))
for item in entries.values():
    if item['enabled']:item['notes']=item['notes'].replace(' Cuss rates this as clean; disabled pending review.',' Cuss rates this as clean; enabled by GBR’s explicit classification.')
sources.extend([
 dict(id='gbr',url='https://github.com/stst368-code/good-boy-records',licence='Project-authored',status='curated',notes='Existing vocabulary, user-provided examples and independently curated drinking slang; not copied from the research appendix.'),
 dict(id='ldnoobw-v2',url='https://github.com/LDNOOBWV2/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words_V2',licence='CC0-1.0 claimed; heterogeneous upstream sources',status='not-imported',notes='Aggregate includes many upstream projects with differing licences; no wholesale ingestion without a per-source rights audit.'),
 dict(id='drunkonyms-paper',url='https://doi.org/10.1515/gcla-2023-0007',licence='CC-BY-NC-ND-4.0',status='reference-only',notes='546-item appendix not incorporated: non-commercial/no-derivatives terms are unsuitable for this redistributed editable baseline.')])
# Derived v2 compatibility lists are generated, never the source of truth.
items=sorted(entries.values(),key=lambda e:e['normalised'])
result=dict(version=3,description='Reviewed literals; source ratings remain contextual. Corporate is a comedy filter, not HR compliance.',sources=sources,entries=items,
            words=[e['term'] for e in items if e['enabled'] and 'profanity' in e['modes']],corporate={'words':[e['term'] for e in items if e['enabled'] and e['modes']==['corporate'] and ' ' not in e['normalised']], 'phrases':[e['term'] for e in items if e['enabled'] and e['modes']==['corporate'] and ' ' in e['normalised']]})
folder=Path(__file__).with_name('_data');folder.mkdir(exist_ok=True)
parts=[];batch=[];length=0
def write_part():
    payload=('[\n'+',\n'.join(batch)+'\n]\n').encode('utf-8')
    path=folder/('part-'+str(len(parts)).zfill(3)+'.json');path.write_bytes(payload)
    parts.append({'path':path.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(payload).hexdigest()})
for item in items:
    line=json.dumps(item,ensure_ascii=False,separators=(',',':'))
    if batch and length+len(line.encode('utf-8'))>48000:write_part();batch=[];length=0
    batch.append(line);length+=len(line.encode('utf-8'))+2
if batch:write_part()
manifest={key:value for key,value in result.items() if key!='entries'}
manifest['parts']=parts
(ROOT/'_gbr_censor_words.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
(Path(__file__).with_name('sources.json')).write_text(json.dumps(sources,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(statistics(result),indent=2))
