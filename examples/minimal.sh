#!/usr/bin/env bash
# 最小可跑示例：读取 minimal.env，生成文本 / Markdown / JSON 三份自检报告。
# 在仓库根目录执行：bash examples/minimal.sh
# 退出码与 deploy-doctor 一致：有阻塞项时返回 1，可直接当部署闸门用。
set -euo pipefail

cd "$(dirname "$0")/.."

# shellcheck disable=SC1091
. examples/minimal.env

mkdir -p "$OUT_DIR"

python3 -m deploy_doctor \
  --ports "$PORTS" \
  --disk "$DISK" \
  --md "$OUT_DIR/env-report.md" \
  --json "$OUT_DIR/env-report.json"
