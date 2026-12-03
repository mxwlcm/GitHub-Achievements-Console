#!/usr/bin/env bash
# 一键部署/更新脚本：在服务器任意位置执行 `bash deploy.sh` 即可，
# 无需手动进入 cloud-docker 目录。
set -e

cd "$(dirname "$0")/cloud-docker"

echo "==> 停止旧容器..."
docker compose down

echo "==> 重建并启动..."
docker compose up -d --build

echo "==> 完成！面板地址: http://服务器IP:${HOST_PORT:-8080}"
