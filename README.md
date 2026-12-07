 GitHub 成就控制台

一个可直接部署到云服务器的 GitHub Achievements 自动化控制面板。它把 <a href="https://github.com/Nitrovinzleo/achievements-playground" target="_blank" rel="noopener noreferrer">achievements-playground</a> 的脚本封装成 Docker 容器，并提供中文可视化页面，用来管理成就任务、运行开关、执行间隔和运行日志。

> Token 仅从容器环境变量读取，不写入数据库、页面或日志。本仓库不会保存你的 Token。

## 页面预览

![GitHub Achievements Console 控制面板](assets/console-preview.jpg)

## 功能

- Docker Compose 一键部署，适合云服务器 24 小时运行
- 每个成就独立开启 / 关闭
- 每个成就独立配置目标仓库、Token 环境变量名、执行间隔和数量（间隔预设：1 分钟 / 15 分钟 / 1 小时 / 6 小时 / 12 小时 / 24 小时，也支持自定义）
- 支持手动执行和定时调度
- 支持运行记录，每个成就只显示最近 100 条
-“全部档案成功次数”独立累计，不受运行记录清理影响
- Token 只显示“已配置 / 未配置”，不显示明文
- 内置 SQLite 持久化，配置、开关、运行记录和日志保存在数据卷中
- 批量 PR 的提交编号全局递增，不再每次都生成 `(#1)`；首次运行自动对齐目标仓库最新 PR 号

## 必填项

- 在cloud-docker文件夹里面，.env文件填写用户名、仓库以及Token！（自己在服务器操作，避免Token泄露）
- 如果你下载下来没有 .env 文件，就在cloud-docker文件夹里面自己创建一个（不会的参考.env.example）

## 必填预览
![GitHub Achievements Console 控制面板](assets/console-preview1.png)

## 可获得徽章与等级

| 视觉 | 成就 | 等级 | 如何触发 |
|---|---|---|---|
| <img src="https://github.githubassets.com/assets/quickdraw-default-39c6aec8ff89.png" width="36" align="top" /> | **快速射击**<br>Quickdraw | 单人 | 在创建后 5 分钟内关闭问题或 PR。 |
| <img src="https://github.githubassets.com/assets/yolo-default-be0bbff04951.png" width="36" align="top" /> | **YOLO** | 单人 | 在没有代码审查的情况下合并拉取请求。 |
| <img src="https://github.githubassets.com/assets/pair-extraordinaire-default-579438a20e01.png" width="36" align="top" /> | **绝佳搭档**<br>Pair Extraordinaire | 基础： 1 · 青铜： 10 · 白银： 24 · 黄金： 48 | 合并包含有效 `Co-authored-by:` Git 尾注的提交的 PR。 |
| <img src="https://github.githubassets.com/assets/galaxy-brain-gold-9c2c03fd1acf.png" width="36" align="top" /> | **银河大脑**<br>Galaxy Brain | 基础： 2 · 青铜： 8 · 白银： 16 · 黄金： 32 | 将您的回复标记为 Accepted Answer，用于问答讨论。 |
| <img src="https://github.githubassets.com/assets/pull-shark-default-498c279a747d.png" width="36" align="top" /> | **拉鲨**<br>Pull Shark | 基础： 2 · 青铜： 16 · 白银： 128 · 黄金： 1024 | 将合并请求合并到仓库的默认分支。 |
| <img src="https://github.githubassets.com/assets/public-sponsor-default-9fa68986b057.png" width="36" align="top" /> | **公共赞助商**<br>Public Sponsor | 单人 | 通过 [GitHub Sponsors](https://github.com/sponsors) 赞助任何开源开发者或组织。 |
| <img src="https://github.githubassets.com/assets/starstruck-gold-a35e077693cc.png" width="36" align="top" /> | **星光熠熠**<br>Starstruck | 基础： 16 · 青铜： 128 · 白银： 512 · 黄金： 4096 | 从独特的用户的公共仓库中赚取星标。 |

> 控制台中，公共赞助商 Public Sponsor 与星光熠熠 Starstruck 需手动完成，其余成就均可自动执行。
> 控制台中的"星光熠熠 Starstruck"点亮的是本开源仓库 <a href="https://github.com/mxwlcm/GitHub-Achievements-Console" target="_blank" rel="noopener noreferrer">mxwlcm/GitHub-Achievements-Console</a> 的。你不点击也没事，感谢您使用本开源仓库！！！
> 控制台中，银河大脑 Galaxy Brain  需要开启仓库讨论功能！！！

## 目录结构

```text
.
├── assets/                  截图资源
├── scripts/                 原仓库脚本，Docker 构建时需要
├── deploy.sh                一键部署脚本（bash deploy.sh）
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
cp cloud-docker/.env.example cloud-docker/.env
# 编辑 cloud-docker/.env，填写 ACCESS_PASSWORD、MX_PAT、FRIEND_PAT
bash deploy.sh   # 一键停止 + 重建 + 启动，无需进入 cloud-docker 目录
```

也可以手动执行：

```bash
cd cloud-docker
docker compose down
docker compose up -d --build


日常更新代码后，只需重新执行 `bash deploy.sh` 即可。

浏览器访问：

```text
http://服务器IP:8080
```

详细说明见 [`cloud-docker/README.md`](cloud-docker/README.md)。

## 安全说明

- 本仓库不会保存你的Token。
- `.env.example` 是公开模板，不包含真实 Token。
- GitHub Token 建议使用 Classic PAT，并设置 `repo` 权限。
- 自动化完成后，建议撤销不再使用的 Token。

## License

MIT License. 详见 [LICENSE](LICENSE)。
