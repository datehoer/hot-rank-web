-- Physical sizing only. No recall or latency claim uses these synthetic vectors.
-- Disposable second cluster, local Unix socket. Pass the observed 37-day row count.
\set ON_ERROR_STOP on
DO $$
BEGIN
    IF current_database()<>'hotday_lab' OR current_user<>'lab'
       OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses')<>'' THEN
        RAISE EXCEPTION 'Use a disposable, socket-only lab cluster';
    END IF;
END $$;
CREATE SCHEMA size_lab;
SET search_path=pg_catalog,public;
SET max_parallel_maintenance_workers=1;
SET maintenance_work_mem='2500MB';
SET statement_timeout='40min';
\timing on
-- Produce distinct 1536-dimensional entries, with 16 varying components.
-- The page layout and index options match the real sample, not its distribution.
CREATE UNLOGGED TABLE size_lab.items AS
SELECT i, (ARRAY(SELECT (hashint8extended(i,j) / 9.223372036854776e18)::real
                 FROM generate_series(1,16) j)
           || array_fill(0::real,ARRAY[1520]))::halfvec(1536) AS embedding
FROM generate_series(1, :'population'::integer) i;
CREATE INDEX size_ann ON size_lab.items USING hnsw (embedding halfvec_cosine_ops)
    WITH (m=16, ef_construction=64);
SELECT count(*) AS entries,pg_relation_size('size_lab.size_ann') AS index_bytes,
       round(pg_relation_size('size_lab.size_ann')::numeric / count(*),2) AS bytes_per_entry
FROM size_lab.items;
