-- Local lab aggregate only. No fingerprints, URLs, topics or embeddings in output.
\set ON_ERROR_STOP on
BEGIN READ ONLY;
DO $$
BEGIN
    IF current_database()<>'hotday_lab' OR current_user<>'lab'
       OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses')<>'' THEN
        RAISE EXCEPTION 'Use a disposable socket-only lab cluster';
    END IF;
END $$;
SET LOCAL work_mem='128MB';
SET LOCAL TIME ZONE 'UTC';
SELECT jsonb_build_object('topics',count(*),'sources',count(DISTINCT source),
    'sample',count(embedding),'first',min(first_seen),'last',max(last_seen),
    'bad_sample',count(*) FILTER (WHERE (embedding IS NOT NULL)<>(hashint8(id)&7=0)),
    'windows',(SELECT jsonb_agg(to_jsonb(w) ORDER BY days) FROM
        (SELECT days, count(*) AS active, count(embedding) AS sample,
                count(*) FILTER (WHERE valid) AS searchable,
                count(*) FILTER (WHERE first_seen>=:epoch - 86400::bigint*days) AS first_appeared,
                count(*) FILTER (WHERE first_seen<:epoch - 86400::bigint*days) AS returning
         FROM unnest(ARRAY[1,3,7,30,37,45,90]) days JOIN public.cap_data
           ON last_seen>=:epoch-86400::bigint*days GROUP BY days) w)
) FROM public.cap_data;
SELECT jsonb_agg(to_jsonb(z)) FROM (
    SELECT days, kind, sum(n) AS topics, count(*) AS unique_titles, sum(n-1) AS redundant,
           count(*) FILTER(WHERE sources>1) AS multi_source_groups,
           sum(n) FILTER(WHERE sources>1) AS multi_source_topics,
           sum(sources-1) AS across_sources, sum(n-sources) AS within_source
    FROM (
        SELECT days,kind,fingerprint,count(*) AS n,count(DISTINCT source) AS sources
        FROM public.cap_data d CROSS JOIN LATERAL (
            VALUES ('exact',d.exact),('case_width_space',d.format),('without_punctuation',d.simple)
        ) t(kind,fingerprint)
        JOIN unnest(ARRAY[0,30]) days ON days=0 OR last_seen>=:epoch-86400::bigint*days
        GROUP BY days,kind,fingerprint
    ) groups_by_title GROUP BY days, kind ORDER BY days,kind
) z;
SELECT jsonb_agg(to_jsonb(z)) FROM (
    SELECT (to_timestamp(first_seen) AT TIME ZONE 'UTC')::date AS utc_day,count(*) AS topics
    FROM public.cap_data WHERE first_seen >= (:epoch::bigint/86400 - 30)*86400
      AND first_seen < (:epoch::bigint/86400)*86400
    GROUP BY 1 ORDER BY 1 DESC LIMIT 30
) z;
COMMIT;
