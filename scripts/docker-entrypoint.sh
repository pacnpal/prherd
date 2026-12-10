#!/bin/sh
# Container entrypoint: give the data volume to the user prherd runs as, then drop root.
#
# /data holds the database, the sign-in token and the GitHub sign-ins (config/), so it's kept
# private to that user (0700, files 0600). PUID and PGID pick the user, for a bind mount on a
# NAS that must match a host account; the default is the image's prherd user (10001).
# Started with --user already, it can't change owners, so it only sets the umask.
set -eu

data=${PRHERD_DATA_DIR:-/data}

if [ "$(id -u)" = 0 ]; then
    uid=${PUID:-10001}
    gid=${PGID:-10001}
    mkdir -p "$data/config"
    # Give the user anything that isn't theirs: a fresh volume, a bind mount, config/ just made
    # above, or a file a root `docker exec` left. /data is small, so the walk is quick.
    find "$data" \( ! -uid "$uid" -o ! -gid "$gid" \) -exec chown -h "$uid:$gid" {} +
    chmod 0700 "$data" "$data/config"
    exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$0" "$@"
fi

umask 077
exec "$@"
