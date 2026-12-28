-- Read-only. Match whole-generation and split DiT execution evidence. Never infer
-- a worker from a filename, an unsuccessful attempt or another audio alone.
WITH identity AS (
  SELECT g.id,g.audio_id,g.generation_timestamp,m.yaml_sha256,m.hardware,p.source_sha256
  FROM generations g JOIN generation_metadata m ON m.generation_id=g.id
  LEFT JOIN gbr_cloud_projects p ON p.generation_id=g.id
), linked AS (
  SELECT i.id,l.source_id,l.job_id
  FROM identity i JOIN legacy_output_links l ON l.review_generation_id=i.id
  WHERE l.evidence_level='parameters_match'
    AND json_valid(l.evidence_json)
    AND json_array_length(l.evidence_json,'$.matched_parameters')=8
    AND (SELECT count(DISTINCT value) FROM json_each(l.evidence_json,'$.matched_parameters')
         WHERE value IN ('encoder_cfg','encoder_seed','top_k','sampler','scheduler',
                         'sampler_cfg','sampler_seed','sampler_steps'))=8
    AND json_array_length(l.evidence_json,'$.conflicting_parameters')=0
    AND json_array_length(l.evidence_json,'$.missing_parameters')=0
    AND NOT EXISTS (SELECT 1 FROM legacy_output_links bad
       WHERE bad.review_generation_id=i.id AND bad.evidence_level IN ('conflict','ambiguous'))
    AND EXISTS (
      SELECT 1 FROM legacy_generation_timings d
      WHERE d.source_id=l.source_id AND d.job_id=l.job_id
        AND d.success=1 AND d.stage='audio_download'
        AND (abs((julianday(d.finished_at)-julianday(i.generation_timestamp))*86400)<=2
          OR abs((julianday(d.finished_at)-julianday(i.generation_timestamp))*86400-3600)<=2)
    )
), candidates AS (
  SELECT i.id target_id,l.id linked_id,l.source_id,l.job_id
  FROM identity i JOIN linked l ON l.id=i.id
  UNION
  SELECT i.id,l.id,l.source_id,l.job_id
  FROM identity i JOIN identity s ON s.audio_id=i.audio_id
    AND s.source_sha256=i.source_sha256 AND length(i.source_sha256)=64
    AND s.yaml_sha256=i.yaml_sha256 AND length(i.yaml_sha256)=64
    AND i.source_sha256 NOT GLOB '*[^0-9a-f]*' AND i.yaml_sha256 NOT GLOB '*[^0-9a-f]*'
  JOIN linked l ON l.id=s.id
  WHERE NOT EXISTS (SELECT 1 FROM legacy_output_links bad
      WHERE bad.review_generation_id=i.id AND bad.evidence_level IN ('conflict','ambiguous'))
), unique_job AS (
  SELECT target_id,min(source_id) source_id,min(job_id) job_id,
    min(linked_id) evidence_generation_id
  FROM candidates GROUP BY target_id
  HAVING count(DISTINCT json_array(source_id,job_id))=1
)
SELECT i.id generation_id,i.audio_id,u.evidence_generation_id,u.source_id,u.job_id,
       t.timing_id,t.stage,t.gpu_name,t.worker_name,t.started_at,t.finished_at,
       t.duration_seconds,t.requested_audio_seconds,t.actual_audio_seconds
FROM unique_job u JOIN identity i ON i.id=u.target_id
JOIN legacy_generation_timings t ON t.source_id=u.source_id AND t.job_id=u.job_id
WHERE t.success=1 AND t.stage IN ('full_generation_compute','full_generation_total',
    'sampling_compute','sampling_total','conditioning_compute','conditioning_total','job_total','audio_download')
  AND (i.hardware IS NULL OR trim(i.hardware)='')
ORDER BY i.id,t.timing_id
