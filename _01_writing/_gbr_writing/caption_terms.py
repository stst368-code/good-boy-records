"""Reviewed vocabulary. A line contains labels separated by |, aliases by =.
Only labels with positive evidence in a root are offered for that root.
"""
import re
import unicodedata


def normal(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold()
                    .translate(str.maketrans('‐‑–—-', '     ')).split())


VOCABULARY = {
    'instrument': """
steel-string acoustic guitar=steel string guitar|nylon-string acoustic guitar=nylon string guitar
acoustic guitar=acoustic guitars|electric guitar=electric guitars|slide guitar|pedal steel guitar=pedal steel
bass guitar=bass guitars|electric bass=electric bass guitar|upright bass=double bass|acoustic bass
guitar=guitars|banjo|mandolin|ukulele|fiddle|harmonica|accordion|concertina|recorder|kalimba|music box|clavinet=clavinets|lap steel|lute|sitar
grand piano|acoustic piano|electric piano|Rhodes electric piano=Rhodes=Rhodes-style electric piano=Rhodes-like electric piano
piano=pianos|Hammond organ=Hammond-style organ|organ|keyboard=keyboards|harpsichord|celesta
string section=string ensemble=orchestral strings|strings|violin=violins|viola=violas|cello=cellos|harp
brass section=brass ensemble|brass|trumpet=trumpets|trombone=trombones|bass trombone|French horn=French horns
horn section=horns|saxophone=saxophones=sax|tenor saxophone|alto saxophone|clarinet=clarinets|oboe=oboes|bassoon
tuba=tubas|cornet=cornets|flugelhorn|euphonium=euphoniums|tenor horn=tenor horns|baritone horn=baritone horns
flute=flutes|bamboo flute|țambal=tambal=cimbalom|zither|tin whistle|low whistle|slide whistle|pan flute|woodwinds=woodwind section|erhu|dizi|xiao|guzheng|pipa|koto|shamisen
drum kit=drums=drum set|drum machine|electronic drums|acoustic drums=acoustic drum kit|kick drum=kick=kick drums
snare drum=snare=snares|hi-hat=hi-hats=hihat=hihats|cymbals=cymbal|toms=tom-toms=tom fills|rimshot=rimshots
timpani|taiko=taiko drums|taiko-style drums|tabla|bongos|congas|claves|handclaps=claps=hand claps=clap|tambourine=tambourines|shaker=shakers
percussion|marimba|vibraphone|glockenspiel|bells|chimes|synth pad=synth pads=synthesizer pad=synthesizer pads=pads=synthesized pad=synthesized pads
synth bass=synthesized bass=synthesizer bass|sub-bass|808 bass=808s|bass=bassline|lead synth=synth lead=synthesized lead melody|sampled string melody
synthesizer=synth=synths=synthesizers|turntable=turntables|orchestra
human voice|vocal ensemble|male choir|female choir|mixed choir|choir|tubular bell|finger snaps=snaps|stomps|whistling|beatboxing=vocal percussion|plucked string instrument|bowed string instrument
synthesized textures|synthesized melody|woodblock=woodblocks|gong=gongs|cabasa|cuíca|triangle|cowbell
""",
    'technique': """
fingerpicking=finger-picked=finger-picking=fingerpicked|strumming=strummed|arpeggios=arpeggiated
palm muting=palm-muted=palm-muting|tremolo picking=tremolo-picked|tremolo|pizzicato|legato|staccato
power chords=power-chord|block chords|comping|walking bass|slap bass|thumb slaps|body taps|bowed|plucked
brushed=brushes|muted|distorted=distortion|overdriven=overdrive|syncopated=syncopation|ostinato=ostinatos
sustained|broken chords|chugging|glissando=glissandos|sweeping|stabs|swells|counter-melody=counter-melodies
""",
    'gender': 'male|female',
    'register': 'bass-baritone|baritone=baritones|tenor=tenors|countertenor|alto=altos|contralto|mezzo-soprano|soprano=sopranos|bass=basses',
    'timbre': """
warm|bright|breathy=breathiness|clear|resonant|smooth|gritty=grit|raspy=rasp|gravelly|powerful|soft
deep|rich|airy|ethereal|youthful|crystalline|velvety|smoky|nasal|clean|textured|weathered|guttural
earthy|piercing|delicate|soulful|agile|harsh|husky|mellow|silky|raw|dark|rounded|twang|full-bodied
""",
    'delivery': """
melodic singing|narrative|measured|plainly|crisp pickup|alternating lines=alternates one sung line at a time|behind the pulse|warmly
storytelling|conversational|restrained|whispered=whispering=whisper|spoken word=spoken|rapping=rap=rapped
belting=belted=belt|melismatic=melisma|vibrato|falsetto|chest voice|head voice|mixed voice|legato|staccato
screaming=screams=scream=screamed|growling=growls=growl|shouting=shouted|chanting=chant-like=chant|crooning=crooned
operatic|theatrical|rhythmic|aggressive|laid-back|full-throated|soaring|intimate|emotive|expressive|breathy
percussive|dynamic|powerful|confident|soft|syncopated|nasal|rapid-fire|double-time|ad-libs|vocal runs=runs
scat|yodelling=yodeling|call and response|sustained notes|spoken-sung|half-sung|half-spoken|flow|whistling|beatboxing|articulated|precise|crisp|unforced|unadorned|declarative|unison|gentle|chant-like singing|rhythmic phrasing|soft-spoken|spoken narration
""",
    'backing': """
mixed choir|male choir|female choir|choir=choirs|ensemble|unison|harmony=harmonies|four-part harmony
call and response|gang vocals|backing vocals=background vocals|self-harmonies=self-harmonized|doubling=double-tracking
layered|a cappella|wordless|ad-libs|octaves|thirds|duet|gospel choir
""",
    'groove': """
four-on-the-floor=four to the floor|backbeat|half-time|double-time|swing=swung|shuffle=shuffling|syncopated=syncopation
blast beats=blast beat=blasting|double kick=double bass drum|breakbeat=breakbeats|boom bap|waltz|quickstep|hora
driving|laid-back|steady|brushed|rimshots|offbeat=offbeats|triplets|polyrhythmic|marching|bossa nova
""",
    'effect': """
plate reverb|hall reverb|room reverb=short room reverb|spring reverb|reverb=reverberation
slapback delay=slapback|delay=delays|echo=echoes|saturation|tape saturation|compression=compressed
sidechain compression=side-chain compression|pitch correction|auto-tune=autotune|distortion|doubling=double-tracking
filtering|low-pass filter|high-pass filter|chorus effect|phaser|flanger|panning=panned|stereo widening
vinyl crackle|white noise|risers=riser|reverse cymbal=reverse cymbals|feedback|glitch=glitches|field recordings|thunder|wind chimes|scratching|downlifters=downlifter|vinyl noise|impacts|sweeps|cymbal wash|tape hiss|granular synthesis
""",
    'production': """
wide|narrow|mono=monophonic|stereo|centered=centred|balanced|warm|bright|organic|natural|raw|polished
breathable|uncompressed|compressed|dense|spacious|expansive|punchy|intimate|crisp|airy|gritty|lo-fi
high-fidelity|radio-ready|wall of sound|mid-range focused|dry|saturated|immersive|dynamic range
""",
    'mood': """
melancholic=melancholy|joyful|wistful|longing|nostalgic=nostalgia|triumphant|serene|contemplative
reflective|introspective|intimate|energetic|euphoric|tension|hopeful|yearning|somber=sombre|mysterious
restrained|vulnerable=vulnerability|defiant|aggressive|delicate|solemn|celebratory|uplifting|dreamlike|playful
""",
    'section': """
intro=introduction|verse=verses|pre-chorus=pre-choruses|chorus=choruses|post-chorus=post-choruses
refrain=refrains|bridge|breakdown|drop|instrumental break|solo|interlude|final chorus|outro|coda|finale
""",
    'lifecycle': """
enters=enter=entering=joins=join|throughout|fades in=fade in|fades out=fade out|drops out=drop out
returns=return=returning|builds=build|strips back=strip back|swells=swell|recedes=receding|abrupt stop=hard stop
""",
}

FIELDS = {
    'basic': ('groove', 'instrument'),
    'emotion': ('mood', 'section'),
    'imagery': (),
    'sonics': ('production', 'effect'),
    'timbre': ('gender', 'register', 'timbre', 'delivery', 'backing'),
    'vocal_style': ('delivery', 'section'),
    'harmony': ('backing', 'section'),
    'vocal_fx': ('effect', 'section'),
    **{key: ('instrument', 'technique', 'groove', 'lifecycle', 'section', 'effect')
       for key in ('primary', 'secondary', 'groove', 'textures')},
}


def matcher(lines):
    aliases = {}
    for item in lines.strip().replace('\n', '|').split('|'):
        label, *alternates = item.split('=')
        for term in [label, *alternates]:
            aliases[normal(term)] = label
    pattern = '|'.join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    return re.compile(r'\b(?:' + pattern + r')\b'), aliases


MATCHERS = {kind: matcher(lines) for kind, lines in VOCABULARY.items()}
