#!/usr/bin/env bash
# The cloud database (Docs/CLOUD.md) is a pg_dump kept in the release "db" of this private repository.
#
#   deploy/cloud/db.sh restore   download the newest dump and load it into the Postgres container "pg"
#   deploy/cloud/db.sh save      dump the container's database and upload it; the dump before stays as a fallback
#   deploy/cloud/db.sh seed FILE upload a dump made elsewhere (first setup, or moving the data back to the cloud)
#
# Needs gh (GH_TOKEN in Actions) and, for restore/save, docker with the container "pg" (postgres:17): the runner's
# own pg_dump is older than the server. Assets: aquascout.dump (newest), aquascout-prev.dump (the one before).
set -euo pipefail
REL=db
REPO=${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}
DIR=${RUNNER_TEMP:-/tmp}/hitseer-db
mkdir -p "$DIR"

asset_id() {  # asset id by name, empty when missing
  gh api "repos/$REPO/releases/tags/$REL" --jq ".assets[] | select(.name == \"$1\") | .id" 2>/dev/null || true
}

upload() {  # upload FILE as aquascout-new.dump, then rotate: newest -> prev, new -> newest
  cp "$1" "$DIR/aquascout-new.dump.tmp" && mv "$DIR/aquascout-new.dump.tmp" "$DIR/aquascout-new.dump"
  gh release view "$REL" --repo "$REPO" >/dev/null 2>&1 ||
    gh release create "$REL" --repo "$REPO" --title "Database for cloud runs" \
      --notes "pg_dump of the HitSeer AI database, read and replaced by .github/workflows/cloud.yml. Private: never make this repository public." >/dev/null
  gh release upload "$REL" "$DIR/aquascout-new.dump" --repo "$REPO" --clobber
  # The old dumps are renamed only after the new one is fully uploaded, so a failed upload loses nothing.
  local prev cur new
  prev=$(asset_id aquascout-prev.dump); cur=$(asset_id aquascout.dump); new=$(asset_id aquascout-new.dump)
  [ -z "$new" ] && { echo "upload did not arrive" >&2; exit 1; }
  if [ -n "$cur" ]; then
    [ -n "$prev" ] && gh api -X DELETE "repos/$REPO/releases/assets/$prev"
    gh api -X PATCH "repos/$REPO/releases/assets/$cur" -f name=aquascout-prev.dump >/dev/null
  fi
  gh api -X PATCH "repos/$REPO/releases/assets/$new" -f name=aquascout.dump >/dev/null
}

case "${1:-}" in
  restore)
    for name in aquascout.dump aquascout-new.dump aquascout-prev.dump; do
      gh release download "$REL" --repo "$REPO" --pattern "$name" --dir "$DIR" --clobber 2>/dev/null || continue
      echo "restoring $name ($(du -h "$DIR/$name" | cut -f1))"
      docker exec pg dropdb -U postgres --if-exists aquascout
      docker exec pg createdb -U postgres aquascout
      docker cp "$DIR/$name" pg:/tmp/restore.dump
      if docker exec pg pg_restore -U postgres -d aquascout --no-owner --no-acl -j 2 /tmp/restore.dump; then
        docker exec pg psql -U postgres -d aquascout -qc "ANALYZE"
        exit 0
      fi
      echo "$name did not restore cleanly, trying the next one" >&2
    done
    echo "no usable dump in release '$REL'" >&2
    exit 1
    ;;
  save)
    n=$(docker exec pg psql -U postgres -d aquascout -tAc "SELECT count(*) FROM apps")
    if [ "${n:-0}" -lt "${MIN_APPS:-1000}" ]; then
      echo "only ${n:-0} apps: not replacing the saved database" >&2
      exit 1
    fi
    docker exec pg pg_dump -U postgres -Fc -Z 6 -f /tmp/save.dump aquascout
    docker cp pg:/tmp/save.dump "$DIR/save.dump"
    upload "$DIR/save.dump"
    echo "saved: $n apps, $(du -h "$DIR/save.dump" | cut -f1)"
    ;;
  seed)
    [ -f "${2:-}" ] || { echo "usage: $0 seed FILE.dump" >&2; exit 2; }
    upload "$2"
    echo "seeded from $2"
    ;;
  *)
    sed -n '2,10p' "$0"
    exit 2
    ;;
esac
