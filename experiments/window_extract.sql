-- Run on an authorized restored copy. Select one fixed UTC cut and bounded ID interval.
-- Output is private, including title fingerprints and embeddings. Do not commit or share it.
-- In psql use -XqAt -v ON_ERROR_STOP=1 -v epoch=... -v after_id=... -v through_id=...
\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout='800ms';
SET LOCAL statement_timeout='45s';
SET LOCAL max_parallel_workers_per_gather=0;
COPY (
    SELECT id,source,first_seen,last_seen,NULLIF(BTRIM(url),'') IS NOT NULL,
        CASE WHEN (hashint8(id) & 7)=0 THEN hot_value END,
        substring(sha256(convert_to(title,'UTF8')) FROM 1 FOR 16),
        substring(sha256(convert_to(lower(regexp_replace(normalize(title,NFKC),
            '[[:space:]]+','','g')),'UTF8')) FROM 1 FOR 16),
        substring(sha256(convert_to(lower(regexp_replace(normalize(title,NFKC),
            '[[:punct:][:space:]]+','','g')),'UTF8')) FROM 1 FOR 16),
        CASE WHEN (hashint8(id) & 7)=0 THEN embedding END
    FROM public.hot_topic
    WHERE id > :'after_id'::bigint AND id <= :'through_id'::bigint AND last_seen <= :'epoch'::bigint
    ORDER BY id
) TO STDOUT (FORMAT binary);
COMMIT;
