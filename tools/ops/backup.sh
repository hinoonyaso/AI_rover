#!/bin/sh
# Back up only the operations database to a private directory. JETINSPECT_DB=mysql|postgresql picks the database
# (default mysql until the switch, prd/postgresql-switch.md P4); a second argument names another database.
# 한글: 운영 DB만 사용자 전용 디렉터리에 백업한다. JETINSPECT_DB로 MySQL/PostgreSQL을 고른다.
set -eu
ops_root="$HOME/.local/share/jetinspect-ops"
backend="${JETINSPECT_DB:-mysql}"
database="${1:-jetinspect}"
umask 077
mkdir -p "$ops_root/backups"
stamp=$(date +%Y%m%d-%H%M%S)
case "$backend" in
  mysql)
    file="$ops_root/backups/jetinspect-$stamp.sql"
    LD_LIBRARY_PATH="$ops_root/mysql-root/usr/lib/aarch64-linux-gnu" "$ops_root/mysql/bin/mysqldump" --no-defaults --protocol=socket --socket="$ops_root/mysql-run/mysql.sock" --user=root --single-transaction --set-gtid-purged=OFF "$database" > "$file"
    ;;
  postgresql)
    # Custom format: restore with pg_restore -d <db> <file>. / 복원은 pg_restore
    file="$ops_root/backups/jetinspect-pg-$stamp.dump"
    pg_dump --host=/var/run/postgresql --format=custom --no-owner --file="$file" "$database"
    ;;
  *) echo "JETINSPECT_DB must be mysql or postgresql" >&2; exit 2 ;;
esac
printf '백업: %s\n' "$file"
