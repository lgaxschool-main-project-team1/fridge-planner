#!/bin/bash
set -eu
helper_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
export PYTHONUTF8=1
if ! command -v python3 >/dev/null 2>&1; then
  echo 'Python 3.10+ 설치 후 다시 실행해 주세요.'
  read -r -p 'Enter로 종료' ignored
  exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo 'Python 3.10 이상이 필요합니다.'
  exit 1
fi
python3 "$helper_dir/github_helper.py" "$@" || status=$?
read -r -p 'Enter로 종료' ignored
exit "${status:-0}"
