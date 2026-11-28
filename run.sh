#!/usr/bin/env bash
# Runs the five cases and two proofs. Needs Docker, git and Python 3.9+. First run downloads tools.
set -euo pipefail
cd "$(dirname "$0")"
OZ=fcbae5394ae8ad52d8e580a3477db99814b9d565   # OpenZeppelin Contracts v5.5.0
export PYTHONDONTWRITEBYTECODE=1
mkdir -p .work
if [ "$(git -C .work/oz rev-parse HEAD 2>/dev/null || true)" != "$OZ" ]; then
  rm -rf .work/oz; git init -q .work/oz
  git -C .work/oz fetch -q --depth 1 https://github.com/OpenZeppelin/openzeppelin-contracts "$OZ"
  git -C .work/oz checkout -q FETCH_HEAD
fi
docker build -q -t permission-guide-slither - < source/Dockerfile >/dev/null
fail=0
docker run --rm --network none -v "$PWD/source:/source:ro" permission-guide-slither python /source/compare.py || fail=1
python3 chain/run.py || fail=1
echo
if [ $fail -eq 0 ]; then echo "All cases and proofs behaved as described."; else echo "Something differed from the guide."; fi
exit $fail
