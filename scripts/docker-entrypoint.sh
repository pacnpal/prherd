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
    # Only walk the tree when the top is someone else's: a restart stays fast.
    if [ "$(stat -c %u:%g "$data")" != "$uid:$gid" ]; then
        chown -R "$uid:$gid" "$data"
    fi
    chmod 0700 "$data" "$data/config"
    exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$0" "$@"
fi

umask 077
exec "$@"
