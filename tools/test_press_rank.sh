#!/usr/bin/env bash
# Optional regression against the local sibling crawler schema. No networking,
# host database, .env, original config, production volumes, or persistent cluster.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
container=
cleanup() {
  if [[ -n "$container" ]]; then docker stop "$container" >/dev/null; docker rm -v "$container" >/dev/null; fi
  rm -rf -- "$tmp"
}
trap cleanup EXIT
mkdir "$tmp/socket"
chmod 777 "$tmp/socket"
container=$(docker run -d --network none --pull never \
 --tmpfs /var/lib/postgresql/data:rw \
 -v "$tmp/socket:/var/run/postgresql" -e POSTGRES_USER=lab -e POSTGRES_DB=webtest \
 -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:0.8.6-pg16-trixie \
 postgres -c listen_addresses='')
psql=(docker exec -i "$container" psql -X -h /var/run/postgresql -v ON_ERROR_STOP=1 -U lab -d webtest)
for i in {1..100}; do
  if [[ $(docker inspect --format '{{.State.Running}}' "$container") != true ]]; then
    docker logs "$container" | tail -10
    exit 1
  fi
  if [[ "$(docker exec "$container" cat /proc/1/comm)" == postgres ]] && "${psql[@]}" -c 'select 1' >/dev/null 2>&1; then break; fi
  sleep .2
done
for schema in schema current_board; do "${psql[@]}" < "../hotToday/etl/$schema.sql" >/dev/null; done
# Match the crawler's schema for the web branch under test.
embedding_table=$("${psql[@]}" -Atc "SELECT COALESCE(to_regclass('public.hot_topic_embedding'), 'public.hot_topic'::regclass)")
"${psql[@]}" -c "CREATE INDEX idx_hot_topic_embedding_half_hnsw ON $embedding_table USING hnsw ((embedding::halfvec(1536)) halfvec_cosine_ops)" >/dev/null
export HOTRANK_TEST_PG_SOCKET="$tmp/socket" HOTRANK_TEST_PG_PORT=5432
.venv-press/bin/python - <<'PY'
import sys
from types import SimpleNamespace
import pytest
sys.modules['config']=SimpleNamespace(REDIS_DB=0,REDIS_HOST='127.0.0.1',REDIS_PASSWORD=None,REDIS_PORT=1,
    api_headers={}, api_response_url='',base_url='')
sys.exit(pytest.main(['-q','--tb=short','tests/test_latest_board.py','tests/test_rank_query.py','tests/test_rank_postgres.py','tests/test_window_shadow.py']))
PY
