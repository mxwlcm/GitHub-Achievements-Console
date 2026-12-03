# GitHub Achievements Console

一个可直接部署到云服务器的 GitHub Achievements 自动化控制面板。它把 `achievements-playground` 的脚本封装成 Docker 容器，并提供中文可视化页面，用来管理成就任务、运行开关、执行间隔和运行日志。

> Token 只从容器环境变量读取，不写入数据库、页面或日志。`.env` 默认不会提交到 Git。

## 页面预览

![GitHub Achievements Console 控制面板](assets/console-preview.jpg)

## 功能

- Docker Compose 一键部署，适合云服务器 24 小时运行
- 每个成就独立开启 / 关闭
- 每个成就独立配置目标仓库、Token 环境变量名、执行间隔和数量（间隔预设：15 分钟 / 1 小时 / 5 小时 / 12 小时，也支持自定义）
- 支持手动执行和定时调度
- 支持运行记录，每个成就只显示最近 100 条
- “全部档案成功次数”独立累计，不受运行记录清理影响
- Token 只显示“已配置 / 未配置”，不显示明文
- 内置 SQLite 持久化，配置、开关、运行记录和日志保存在数据卷中

## 支持的成就

| 成就 | 自动执行 | 说明 |
|---|---:|---|
| Pull Shark | 是 | 创建并合并 Pull Request |
| Pair Extraordinaire | 是 | 创建带 `Co-authored-by:` 的提交并合并 PR |
| Galaxy Brain | 是 | 创建 Q&A 讨论、回答问题并采纳答案 |
| Quickdraw | 是 | 创建 Issue 并在 5 分钟内关闭 |
| YOLO | 是 | 不经审查直接合并 PR |
| Starstruck | 否 | 需要真实用户给公开仓库加 Star |
| Public Sponsor | 否 | 需要通过 GitHub Sponsors 手动赞助 |

## 目录结构

```text
.
├── assets/                  截图资源
├── scripts/                 原仓库脚本，Docker 构建时需要
└── cloud-docker/            Docker 控制台源码
    ├── Dockerfile
    ├── docker-compose.yml
    ├── .env                 实际生效配置，本地填写，不提交
    ├── .env.example         带注释的配置模板
    ├── README.md
    ├── app/
    └── web/
```

## 快速部署

```bash
cd cloud-docker
cp .env.example .env
# 编辑 .env，填写 ACCESS_PASSWORD、MX_PAT、FRIEND_PAT
docker compose down
docker compose up -d --build
```

浏览器访问：

```text
http://服务器IP:8080
```

详细说明见 [`cloud-docker/README.md`](cloud-docker/README.md)。

## 安全说明

- 不要把填写后的 `.env` 提交到 Git。
- `.env.example` 是公开模板，不包含真实 Token。
- GitHub Token 建议使用 Classic PAT，并设置 `repo` 权限。
- 自动化完成后，建议撤销不再使用的 Token。

## License

MIT License. 详见 [LICENSE](LICENSE)。
