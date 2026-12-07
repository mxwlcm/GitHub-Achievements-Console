# achievements-playground Docker 云端控制台

把 <a href="https://github.com/Nitrovinzleo/achievements-playground" target="_blank" rel="noopener noreferrer">Nitrovinzleo/achievements-playground</a> 改造成适合云服务器长期运行的 Docker 版本：

- Python 标准库后端 + SQLite 持久化，无需额外 pip 依赖
- 中文可视化页面，按成就展示卡片、开关、执行按钮、配置和运行日志
- 每个成就独立开启/关闭，独立设置执行间隔、每次数量、目标仓库和 Token 环境变量名
- 内置调度器，容器启动后 24 小时后台运行
- Token 只从容器环境变量读取，不写入数据库、页面或日志

---

## 1. 目录关系

```text
achievements-playground-main/
├── scripts/                    # 原仓库脚本，Pull Shark / Pair 会直接复用
└── cloud-docker/               # 本 Docker 控制台
    ├── Dockerfile
    ├── docker-compose.yml
    ├── .env.example
    ├── app/
    │   ├── server.py           # API + SQLite + 调度器
    │   └── jobs.py             # 各成就执行器
    ├── web/
    │   ├── index.html
    │   ├── app.js
    │   └── styles.css
    └── data/                   # 容器内 /app/data 的挂载目录
```

---

## 2. 云服务器部署

### 2.1 准备

服务器需要：

- Docker 20.10+
- Docker Compose v2
- 开放一个端口，例如 `8080`
- 可访问 `api.github.com`

把整个 `achievements-playground-main` 目录上传到服务器，例如：

```bash
/opt/achievements-playground-main
```

### 2.2 配置环境变量

```bash
cd /opt/achievements-playground-main/cloud-docker
# 包内已经自带 .env，直接编辑即可
nano .env
```

`.env.example` 是带详细中文注释的填写模板，`.env` 才是 Docker Compose 实际读取的文件。

至少修改：

```env
ACCESS_PASSWORD=your-strong-password
MX_PAT=ghp_xxxxxxxxxxxxxxxx
FRIEND_PAT=ghp_yyyyyyyyyyyyyyyy
```

Token 要求：

- 使用 **Classic PAT**（`ghp_...`），不要使用 fine-grained token
- 需要 `repo` 权限
- 如果要写朋友的仓库，朋友账号必须是该仓库 collaborator 或 owner
- Galaxy Brain 需要两个不同账号的 Token：提问者与回答者

### 2.3 启动

```bash
docker compose up -d --build
docker compose logs -f
```

浏览器打开：

```text
http://服务器IP:8080
```

输入 `.env` 里的 `ACCESS_PASSWORD`。

---

## 3. 页面怎么用

### 3.1 账号档案

页面默认有两个档案：

- `账号 A（主号）`
- `账号 B（好友号）`

每个档案可配置：

- 目标仓库 `owner/repo`
- 主 Token 环境变量名
- 提问者 Token 环境变量名
- 回答者 Token 环境变量名
- 默认共同作者名称和邮箱

页面不会显示 Token 明文，只显示某个环境变量是否已配置。

### 3.2 每个成就的开关

每张成就卡片都有：

- 右上角开关：开启/关闭自动执行
- `立即执行`：手动运行一次
- `配置`：单独设置间隔、数量、目标仓库、Token 环境变量名等
- 状态标签：待执行 / 执行中 / 上次成功 / 上次失败 / 手动成就
- 下次执行时间
- 最近一次执行结果

调度器每 20 秒检查一次到期的已开启任务。

执行间隔提供快捷预设：**1 分钟 / 15 分钟 / 1 小时 / 6 小时 / 12 小时 / 24 小时**。如果当前配置不是预设值（例如数据库里已有的 30 分钟），下拉框会显示“自定义”，也可以选择“自定义时间…”手动输入分钟数，旧配置不会丢失。

### 3.3 日志与运行记录

每张可自动执行的成就卡片都有“运行记录”按钮，点开后只显示当前档案、当前成就最近 100 条记录。点击其中一条可打开右侧日志抽屉查看完整输出。运行中的任务每 3 秒自动刷新日志。

数据库会自动清理旧记录，只保留最近 100 条运行记录；超过 100 条后，更早的记录会被删除。

“全部档案成功次数”是累计计数，统计所有账号档案历史上执行成功的任务次数；它不依赖最近 100 条运行记录，所以不会因为旧日志被清理而丢失。

---

## 4. 各成就执行方式

| 成就 | 自动执行 | 说明 |
|---|---:|---|
| Pull Shark | 是 | 复用 `scripts/pull-shark-batch.py` 创建并合并 PR |
| Pair Extraordinaire | 是 | 复用同一脚本，并附加 `Co-authored-by:` |

> 批量脚本的提交标题编号（例如 `feat(tracker): ... (#1964)`）由脚本自己维护：首次运行会从目标仓库最新 PR 号 +1 开始，之后按仓库和默认分支分别持久化递增，不再每次都从 `(#1)` 开始。这个编号会同步用于分支名 `b<编号>` 和文件内容。状态保存在源码根目录的 `.achievement_batch_state.json`（已加入 `.gitignore`），可以用 `--start-index` 手动覆盖。
| Galaxy Brain | 是 | GraphQL 创建讨论、回答并标记 Accepted Answer |
| Quickdraw | 是 | 创建 Issue 并在 3 秒后关闭，逻辑来自 `quickdraw.sh` |
| YOLO | 是 | 创建并直接合并 PR，不请求 review |
| Starstruck | 手动 | 页面开关控制，手动点亮本开源仓库 [mxwlcm/GitHub-Achievements-Console](https://github.com/mxwlcm/GitHub-Achievements-Console) 的 Star，已点亮自动跳过 |
| Public Sponsor | 否 | 需要在 GitHub Sponsors 页面手动赞助 |

> Public Sponsor 与 Starstruck 都是手动成就，调度器不会自动执行它们。
> Starstruck 点亮的是本开源仓库 [mxwlcm/GitHub-Achievements-Console](https://github.com/mxwlcm/GitHub-Achievements-Console)：页面开关开启后点“立即执行”运行一次。

---

## 5. 重要注意事项

### Pair Extraordinaire 的归属

成就主要计入 `Co-authored-by:` 里的账号：

- 想让账号 A 获得成就：账号 B 创建提交，账号 A 写进 `Co-authored-by`
- 想让账号 B 获得成就：账号 A 创建提交，账号 B 写进 `Co-authored-by`

所以配置 `co_author_name` / `co_author_email` 时不要填反。

**推荐做法：两个账号的任务都把共同作者留空**。留空时控制台会自动交叉配置——取另一个账号档案的 `owner`，并通过 GitHub API 查询其 ID 自动拼出 noreply 邮箱（`ID+用户名@users.noreply.github.com`），不会填错。也可以在任务配置里手动指定（手动配置优先于自动）。

### 如何获取 Co-authored-by 的 noreply 邮箱

GitHub 为每个账号提供一个专用的 noreply 邮箱，格式固定为：

```text
{user_id}+{username}@users.noreply.github.com
```

其中：

- `user_id`：GitHub 数字用户 ID
- `username`：GitHub 用户名

获取方式一：登录目标 GitHub 账号，打开：

```text
Settings → Emails
```

在邮箱列表中可以看到形如：

```text
<数字ID>+<用户名>@users.noreply.github.com
```

的 GitHub 专用邮箱。

获取方式二：用该账号的 Token 调用 GitHub API：

```bash
curl -s \
  -H "Authorization: Bearer <TOKEN>" \
  https://api.github.com/user
```

返回结果里的 `id` 和 `login` 就是用户 ID 和用户名，然后按格式组合：

```text
{id}+{login}@users.noreply.github.com
```

示例（仅为占位符）：

```text
username = friend_username
user_id  = friend_id

邮箱 = friend_id+friend_username@users.noreply.github.com
```

注意：

- 不要填写个人真实邮箱，使用 GitHub noreply 邮箱可以避免暴露隐私。
- `username` 必须和 GitHub 登录名一致，大小写也要一致。
- 共同作者邮箱必须属于 `Co-authored-by` 里写的那个账号，不能填错账号。
- 不要使用主账号的邮箱去给好友做共同作者。

### Galaxy Brain 前提

- 仓库必须启用 Discussions
- 必须有 Q&A 分类，并允许 Accepted Answer
- 提问者和回答者必须是不同账号
- 自己和自己采纳不会计入

### GitHub 成就显示延迟

触发条件满足不等于页面立刻显示。Pull Shark 和 Pair Extraordinaire 通常需要 24–72 小时异步计算，页面没显示不代表脚本没成功。

---

## 6. 数据持久化

容器内数据保存在：

```text
/app/data/state.db
```

对应宿主机：

```text
cloud-docker/data/state.db
```

里面只保存：

- 档案配置
- 任务开关和执行参数
- 执行记录
- 日志文本

不会保存 Token 明文。

运行记录表 `runs` 会自动清理，只保留最近 100 条；更早的记录会被物理删除。

---

## 7. 常用运维命令

```bash
# 查看状态
docker compose ps

# 查看日志
docker compose logs -f achievements-panel

# 重启
docker compose restart

# 更新代码后重建
docker compose up -d --build

# 停止
docker compose down
```

---

## 8. 安全建议

1. `ACCESS_PASSWORD` 必须改成强密码。
2. 本仓库不会保存你的Token。
3. 不建议把面板直接裸奔在公网，最好配合安全组白名单或反代 HTTPS。
4. 自动化完成后及时在 GitHub 撤销不再使用的 Token。
5. 不要把 Token 粘贴到聊天、截图或任何公开场合；Token 一旦泄露，请立即在 GitHub 上撤销并重新生成。

---

## 9. 故障排查

### 页面显示 Token 未配置

检查 `.env` 是否填写，并重启容器：

```bash
docker compose restart
```

### Pair Extraordinaire 报 404

通常是写目标仓库的 Token 没有权限。确认该账号是 owner 或 collaborator。

### Galaxy Brain 报找不到 Q&A 分类

到仓库 Settings → Features → Discussions 启用讨论，并创建可采纳答案的 Q&A 分类。

### 手动执行时报脚本退出码非 0

查看日志抽屉里的完整输出，通常是 GitHub API 限流、Token 权限或仓库名配置错误。

---

## 10. 本地开发运行

不启动 Docker 时，也可以在源码目录直接跑：

```bash
cd cloud-docker
DATA_DIR=./data APP_PORT=8080 SOURCE_ROOT=.. python app/server.py
```

然后访问 `http://127.0.0.1:8080`。
