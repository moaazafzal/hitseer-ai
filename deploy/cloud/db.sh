#!/usr/bin/env bash
# The cloud database (Docs/CLOUD.md) is a pg_dump kept, encrypted, in the release "db" of this public repository.
#
#   deploy/cloud/db.sh restore     download the newest dump, decrypt it, load it into the Postgres container "pg"
#   deploy/cloud/db.sh save        dump the container's database, encrypt and upload it; the dump before stays as a fallback
#   deploy/cloud/db.sh seed FILE   encrypt and upload a dump made elsewhere (first setup, or moving the data back to the cloud)
#   deploy/cloud/db.sh fetch FILE  download and decrypt the newest dump (to run the full app on a Mac)
#   deploy/cloud/db.sh save-google FILE    encrypt and upload the weekly read of Google's ads (workflow google-ads)
#   deploy/cloud/db.sh fetch-google FILE   download and decrypt it, for the job google_ads
#
# Every command needs SCOUT_DB_KEY: the passphrase in the repository secret DB_KEY (the owner keeps a copy). The
# release is public, so nothing is ever uploaded there unencrypted. Also needs gh (GH_TOKEN in Actions) and, for
# restore/save, docker with the container "pg" (postgres:17): the runner's own pg_dump is older than the server.
# Assets: aquascout.dump.enc (newest), aquascout-prev.dump.enc (the one before), google-ads.jsonl.gz.enc.
set -euo pipefail
REL=db
GOOGLE=google-ads.jsonl.gz.enc
REPO=${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}
DIR=${RUNNER_TEMP:-/tmp}/hitseer-db
OPENSSL=${OPENSSL:-$(command -v /opt/homebrew/opt/openssl@3/bin/openssl || command -v openssl)}
mkdir -p "$DIR"
chmod 700 "$DIR"

if [ -z "${SCOUT_DB_KEY:-}" ]; then
  echo "SCOUT_DB_KEY is not set: the dumps are encrypted with it (repository secret DB_KEY)" >&2
  exit 2
fi
export SCOUT_DB_KEY

encrypt() {  # encrypt IN OUT (AES-256-CBC, PBKDF2; the passphrase never appears on a command line)
  "$OPENSSL" enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:SCOUT_DB_KEY -in "$1" -out "$2"
}

is_dump() { [ "$(head -c 5 "$1")" = "PGDMP" ]; }

decrypt() {  # decrypt IN OUT CHECK..., where CHECK... OUT tells whether it is what it should be (a wrong key fails here)
  if "$OPENSSL" enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:SCOUT_DB_KEY -in "$1" -out "$2" && "${@:3}" "$2"; then
    return 0
  fi
  rm -f "$2"
  return 1
}

asset_id() {  # asset id by name, empty when missing
  gh api "repos/$REPO/releases/tags/$REL" --jq ".assets[] | select(.name == \"$1\") | .id" 2>/dev/null || true
}

upload() {  # encrypt DUMP, upload it as aquascout-new.dump.enc, then rotate: newest -> prev, new -> newest
  encrypt "$1" "$DIR/aquascout-new.dump.enc"
  gh release view "$REL" --repo "$REPO" >/dev/null 2>&1 ||
    gh release create "$REL" --repo "$REPO" --title "Database for cloud runs" \
      --notes "Encrypted pg_dump of the HitSeer AI database (AES-256, key in the repository secret DB_KEY), read and replaced by .github/workflows/cloud.yml. Never upload a dump here unencrypted." >/dev/null
  gh release upload "$REL" "$DIR/aquascout-new.dump.enc" --repo "$REPO" --clobber
  # The old dumps are renamed only after the new one is fully uploaded, so a failed upload loses nothing.
  local prev cur new
  prev=$(asset_id aquascout-prev.dump.enc); cur=$(asset_id aquascout.dump.enc); new=$(asset_id aquascout-new.dump.enc)
  [ -z "$new" ] && { echo "upload did not arrive" >&2; exit 1; }
  if [ -n "$cur" ]; then
    [ -n "$prev" ] && gh api -X DELETE "repos/$REPO/releases/assets/$prev"
    gh api -X PATCH "repos/$REPO/releases/assets/$cur" -f name=aquascout-prev.dump.enc >/dev/null
  fi
  gh api -X PATCH "repos/$REPO/releases/assets/$new" -f name=aquascout.dump.enc >/dev/null
  rm -f "$DIR/aquascout-new.dump.enc"
}

newest() {  # newest dump that downloads and decrypts, into FILE
  for name in aquascout.dump.enc aquascout-new.dump.enc aquascout-prev.dump.enc; do
    gh release download "$REL" --repo "$REPO" --pattern "$name" --dir "$DIR" --clobber 2>/dev/null || continue
    if decrypt "$DIR/$name" "$1" is_dump; then
      echo "using $name ($(du -h "$DIR/$name" | cut -f1))" >&2
      return 0
    fi
    echo "$name did not decrypt, trying the next one" >&2
  done
  return 1
}

case "${1:-}" in
  restore)
    for attempt in 1 2 3; do
      newest "$DIR/restore.dump" || { echo "no usable dump in release '$REL'" >&2; exit 1; }
      docker exec pg dropdb -U postgres --if-exists aquascout
      docker exec pg createdb -U postgres aquascout
      docker cp "$DIR/restore.dump" pg:/tmp/restore.dump
      if docker exec pg pg_restore -U postgres -d aquascout --no-owner --no-acl -j 2 /tmp/restore.dump; then
        docker exec pg psql -U postgres -d aquascout -qc "ANALYZE"
        rm -f "$DIR/restore.dump"
        exit 0
      fi
      echo "restore attempt $attempt failed" >&2
    done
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
    rm -f "$DIR/save.dump"
    ;;
  seed)
    [ -f "${2:-}" ] || { echo "usage: $0 seed FILE.dump" >&2; exit 2; }
    is_dump "$2" || { echo "$2 is not a pg_dump custom-format file (pg_dump -Fc)" >&2; exit 2; }
    upload "$2"
    echo "seeded from $2 (encrypted)"
    ;;
  fetch)
    [ -n "${2:-}" ] || { echo "usage: $0 fetch OUT.dump" >&2; exit 2; }
    newest "$2" || { echo "no usable dump in release '$REL'" >&2; exit 1; }
    echo "decrypted to $2: pg_restore --no-owner --no-acl -d aquascout $2"
    ;;
  save-google)
    gzip -t "${2:?usage: $0 save-google FILE.jsonl.gz}"
    encrypt "$2" "$DIR/$GOOGLE"
    gh release upload "$REL" "$DIR/$GOOGLE" --repo "$REPO" --clobber
    echo "saved the read of Google's ads ($(du -h "$DIR/$GOOGLE" | cut -f1))"
    rm -f "$DIR/$GOOGLE"
    ;;
  fetch-google)
    [ -n "${2:-}" ] || { echo "usage: $0 fetch-google OUT.jsonl.gz" >&2; exit 2; }
    gh release download "$REL" --repo "$REPO" --pattern "$GOOGLE" --dir "$DIR" --clobber
    decrypt "$DIR/$GOOGLE" "$2" gzip -t
    rm -f "$DIR/$GOOGLE"
    ;;
  *)
    sed -n '2,14p' "$0"
    exit 2
    ;;
esac
