#!/bin/sh
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR/.."
if [ "$(uname -s)" != Darwin ]; then
    echo 'This launcher requires macOS; use Docker Compose on Windows.' >&2
    exit 1
fi
action=${1:-status}
if [ "$action" = install ]; then
    python3 -m venv .venv
    .venv/bin/python -m pip install 'playwright==1.58.0' 'python-dotenv==1.2.1'
    .venv/bin/python -m playwright install chromium
elif [ ! -x .venv/bin/python ]; then
    echo 'Install first: bash scripts/service-mac.sh install' >&2
    exit 1
fi

case "$action" in
    update|restart)
        if [ "$#" -ne 1 ]; then
            echo "Usage: bash scripts/service-mac.sh $action" >&2
            exit 1
        fi
        ;;
esac

if [ "$action" = update ]; then
    # Finish Git operations before interrupting the LaunchAgent.
    if ! git diff --quiet HEAD -- || ! git diff --cached --quiet; then
        echo 'Commit or stash tracked changes before updating. Service left untouched.' >&2
        exit 1
    fi
    git fetch origin refs/heads/main:refs/remotes/origin/main
    latest=$(git rev-parse refs/remotes/origin/main)
    for ref in HEAD refs/heads/main; do
        if git rev-parse --quiet --verify "$ref" >/dev/null && ! git merge-base --is-ancestor "$ref" "$latest"; then
            echo "Local commits on $ref are missing from origin/main. Service left untouched." >&2
            exit 1
        fi
    done
    git switch main
    git merge --ff-only "$latest"
    if [ "$(git rev-parse HEAD)" != "$latest" ]; then
        echo 'Could not verify the update. Service left untouched.' >&2
        exit 1
    fi
    # Run the newly checked-out launcher, even if this script itself changed.
    exec sh "$SCRIPT_DIR/service-mac.sh" restart
fi

if [ "$action" = restart ]; then
    .venv/bin/python -m dragonbot.macos_service stop
    .venv/bin/python -m dragonbot.macos_service start
    set -- status
fi

if [ "${1:-status}" = status ] && git rev-parse --verify HEAD >/dev/null 2>&1; then
    printf 'Checkout: %s  ' "$(git branch --show-current)"
    git --no-pager log -1 --oneline
fi
exec .venv/bin/python -m dragonbot.macos_service "$@"
