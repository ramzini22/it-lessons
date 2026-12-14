#!/bin/sh
set -eu
mkdir -p /app/data
chown app:app /app/data
exec /usr/sbin/runuser --user app -- "$@"
