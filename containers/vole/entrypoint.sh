#!/bin/sh
# Entrypoint for the Vole container.
#
# A package installs an instance and then starts it. An image cannot install at
# run time, so the first process does the part that has to happen once: creating
# the database and the repository tree the configuration names. `vole admin init`
# is idempotent, so running it on every start changes nothing after the first.
set -eu

vole admin init --config "$VOLE_CONFIG" >/dev/null

# `docker run <image> admin account list` runs that command instead of the
# server, which is how accounts, repositories, and backups are made in a
# container.
exec vole "$@"
