"""Inline catalogue identity joins to avoid materialising the entire identity view
on every paged recording read. The expressions match gbr_catalogue_recordings.
"""
def joins(g='g', c='c', m='m', take='t'):
    song=f"CAST(coalesce({take}.song_key,identity_parent.song_key,json_extract(CASE WHEN json_valid({c}.source_json) THEN {c}.source_json ELSE '{{}}' END,'$.recording.song_key'),json_extract(CASE WHEN json_valid({c}.source_json) THEN {c}.source_json ELSE '{{}}' END,'$.recording.song_id'),json_extract(CASE WHEN json_valid({m}.parsed_json) THEN {m}.parsed_json ELSE '{{}}' END,'$.song_id'),'local-'||{g}.song_id) AS TEXT)"
    variant=f"""CAST(coalesce(identity_assignment.variant_key,json_extract(CASE WHEN json_valid({c}.source_json) THEN {c}.source_json ELSE '{{}}' END,'$.recording.variant_id'),json_extract(CASE WHEN json_valid({m}.parsed_json) THEN {m}.parsed_json ELSE '{{}}' END,'$.variant_id'),
    (SELECT CASE WHEN count(DISTINCT r.variant_id)=1 THEN min(r.variant_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id={g}.id)) AS TEXT)"""
    caption=f"""coalesce(nullif(identity_assignment.caption_id,''),
    (SELECT CASE WHEN count(DISTINCT rc.caption_id)=1 THEN min(rc.caption_id) END FROM generation_output_links l JOIN gbr_catalogue_run_captions rc ON rc.run_id=l.run_id WHERE l.review_generation_id={g}.id),
    nullif(json_extract(CASE WHEN json_valid({c}.source_json) THEN {c}.source_json ELSE '{{}}' END,'$.recording.caption_id'),''),nullif(json_extract(CASE WHEN json_valid({m}.parsed_json) THEN {m}.parsed_json ELSE '{{}}' END,'$.caption_template_id'),''),nullif(nullif(json_extract(CASE WHEN json_valid({m}.parsed_json) THEN {m}.parsed_json ELSE '{{}}' END,'$.template_id'),''),'gbr-music-full'),
    (SELECT CASE WHEN count(DISTINCT r.template_id)=1 THEN min(r.template_id) END FROM generation_output_links l JOIN generation_runs r ON r.id=l.run_id WHERE l.review_generation_id={g}.id AND r.template_id<>'gbr-music-full'))"""
    sql=f"""LEFT JOIN gbr_catalogue_recording_assignments identity_assignment ON identity_assignment.generation_id={g}.id
    LEFT JOIN gbr_catalogue_recording_parents identity_parent ON identity_parent.generation_id={g}.id
    LEFT JOIN catalogue_songs identity_song ON identity_song.song_id={song}
    LEFT JOIN catalogue_variants identity_variant ON identity_variant.song_id=identity_song.song_id AND identity_variant.variant_id={variant}
    LEFT JOIN gbr_catalogue_caption_identity identity_caption ON identity_caption.caption_id={caption}"""
    fields=dict(song_key=song,caption_version='identity_caption.version',catalogue_title='identity_song.title',variant_key=variant,variant_name="json_extract(CASE WHEN json_valid(identity_variant.metadata_json) THEN identity_variant.metadata_json ELSE '{}' END,'$.version_name')",caption_id=caption,caption_root='identity_caption.root',caption_style='identity_caption.style',parent_exists='(identity_song.song_id IS NOT NULL)',variant_exists='(identity_variant.variant_id IS NOT NULL)')
    return sql,fields
