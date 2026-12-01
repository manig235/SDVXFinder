-- Measured physical objects; source game chain counts are stored in metadata_json.
SELECT * FROM chart_counts ORDER BY chart_key, kind;

-- Highest per-measure button start rate for each chart; this is not a difficulty rank.
WITH ranked AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY title ORDER BY button_start_rate DESC,measure) AS rn
  FROM button_start_peaks
)
SELECT title,measure,button_start_count,button_start_rate FROM ranked WHERE rn=1;

-- A concrete phrase, with all original pixel/source fields retained in raw_json.
SELECT e.id,e.kind,e.lane,e.start_measure,e.start_beat,e.end_measure,e.end_beat,e.raw_json
FROM events e JOIN charts c ON c.id=e.chart_id
WHERE c.chart_key='bi-mxm' AND e.lane='BT-B' AND e.start_measure BETWEEN 61 AND 68
ORDER BY e.start_q;

-- Primary gameplay class and secondary shapes/rhythms are separate columns.
SELECT c.title,p.start_measure,p.end_measure,p.primary_label,p.secondary_json
FROM patterns p JOIN charts c ON c.id=p.chart_id
WHERE p.primary_label LIKE '%BT·FX%'
ORDER BY c.title,p.start_measure;

-- Source geometry for a knob path can be reconstructed without using a label.
SELECT c.title,p.path_id,p.seq,p.measure,p.beat_offset,p.position
FROM knob_points p JOIN charts c ON c.id=p.chart_id
WHERE c.chart_key='chrono-diver-pendulums-mxm'
ORDER BY p.path_id,p.seq;
