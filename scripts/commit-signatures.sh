#!/bin/bash
# Commit new signatures from publish-oci.sh to main, where pages.yml picks them up.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d state/signatures ] || exit 0
git add state/signatures
git diff --cached --quiet && exit 0
git config user.name "oculus-flatpak-bot"
git config user.email "noreply@oculus-desktop.invalid"
git commit --quiet -m "Record image signatures"
# Other publishing jobs push at the same time
for attempt in 1 2 3 4 5 6 7 8; do
    git pull --rebase --autostash -X theirs origin main && git push origin HEAD:main && exit 0
    sleep $((attempt * 5))
done
exit 1
