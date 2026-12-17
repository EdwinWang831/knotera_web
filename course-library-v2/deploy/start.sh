#!/bin/sh
# Use after installation, or after restarting an existing persistent container.
set -eu
DEPLOY_ROOT="${BOOK_SYSTEM_HOME:-/srv/knotera/web}"
cd "$DEPLOY_ROOT"
exec "$DEPLOY_ROOT/course-library-v2/.venv/bin/supervisord" -c "$DEPLOY_ROOT/deploy-runtime/supervisord.conf"
