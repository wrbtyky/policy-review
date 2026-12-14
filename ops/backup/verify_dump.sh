#!/usr/bin/env bash
# Restore only to a disposable, unnetworked database. Never touch production data.
set -euo pipefail
umask 077
[[ $# == 1 && -f $1 ]] || exit 64
DUMP=$1
NAME="policy-review-restore-$(openssl rand -hex 8)"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker run --detach --rm --name "$NAME" --network none \
  --memory 768m --cpus 1 --pids-limit 128 \
  --tmpfs /var/lib/postgresql/data:rw,mode=0700 \
  -e POSTGRES_HOST_AUTH_METHOD=trust \
  -e POSTGRES_USER=policy_review -e POSTGRES_DB=policy_review \
  postgres:17-alpine >/dev/null
ready=0
for _ in $(seq 1 30); do
  if docker exec "$NAME" pg_isready -U policy_review -d policy_review >/dev/null 2>&1; then
    ready=1; break
  fi
  sleep 1
done
[[ $ready == 1 ]] || { echo "隔离恢复数据库未就绪；未通过恢复验证" >&2; exit 1; }
docker exec -i "$NAME" pg_restore --exit-on-error --no-owner --no-acl \
  -U policy_review -d policy_review <"$DUMP" >/dev/null
docker exec "$NAME" psql -U policy_review -d policy_review -Atqc \
  'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '\''public'\'';' \
  | grep -Eq '^[1-9][0-9]*$'
