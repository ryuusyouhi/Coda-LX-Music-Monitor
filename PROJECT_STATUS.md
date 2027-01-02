# 本地发布候选 v2.3.0-rc.1

最近安全修复提交 1a5b12d。下方旧报告为历史记录，当前状态以本节为准。

- 已完成四中心整合、媒体输入与进程限制、13 个迁移、独立数据库恢复、AI 资料分级、VPN 独立测试工作流。未推送或上线。
- 恢复开发先核对 git status 和 git log，再按 README 核对快照。原业务库含历史手工建表，只有两条迁移台账，不能在原库盲目追加迁移。
- Windows 私有快照保存在被忽略的 backups 下。只在独立副本验证迁移。线上历史持久化及数据同步仍需批准。
- 远程集成情况以用户控制台核实为准。GitHub App 拥有全仓权限，远程实时配置未独立验证。高权限或正式操作前重新核定变更范围。
- 本地试验脚本及设计稿仅原机器保留。旧实验可以产生明文诊断，不应直接运行、上传或用来覆盖已确认身份。
- 待办见 TODO.md。已确认绿色视觉不变。

## 历史记录

# Lumos Hub V2.2 项目状态

2026-12-29 · 本地开发分支 feature/lumos-hub-v2 · 基线 23ae705

## 本地运行

使用 Windows、Node.js 26、npm 11 和 Wrangler 4.173.1。首次执行 npm ci 和 npm run db:local，随后 npm run dev。预览 http://127.0.0.1:8788/ 。本地 D1 数据目录为 .wrangler/v22。自动化脚本使用 Python 3.12。

## 资源流向

- web/index.html、hub.css、hub.js 及 assets 下的原始 Logo 构成同一页面。默认影视中心的直播源分类。外观存储键为 lumos-v2。旧页面移到 legacy/web，仅留作参考。
- web/music.js 先读取目录及哈希匹配的检测快照。首次打开音乐中心请求 GET /api/refresh，由 Worker 合并目录、发现记录和已有数据，静态检测后以 NDJSON 返回进度与结果。页面内排序、筛选、复制，不保存伪造历史。延迟为本次请求耗时，未验证播放。
- GET /api/movies 返回 items。可传 category 过滤 single、multi、local、site、live。delivery 决定仅展示上游入口还是提供复制。suspicious 由静态风险规则标记，没有主动测量后台实际流量。
- 0001 和 0002 已应用至本地 D1，已写入公开资源检测结果。MOVIES_DB 计划复用 lumos-hub-movies。数据库标识是本地占位值，不可直接用于生产。线上未变更。
- 本地保护副本在 backups/pre-v2-23ae705.zip，含初始受跟踪文件和原稿，未纳入 Git。
## 2026-12-29 工作区保护

- 当前成果快照为 `本地独立备份目录/Lumos-Hub-V2.2-20261229-212112.zip`。包含未提交的自研源码、设计原稿、Logo、文档、测试、迁移、工作流及旧页面。解压至独立空目录后再安装依赖和应用本地迁移。快照不含 Git 历史、运行时数据库或授权配置。
- 安全扫描发现第三方脚本含疑似固定鉴权值。新 ZIP 排除 Sources 下 helloworld、jiexiang、suyin、xinglan 四个目录中的 latest.js 和 dist/Coda-Local-Sources.zip。五项均与 Git 基线 23ae705 一致。原始标识及现成目录数据未改。先前的开发前备份可能包含这些内容，仅限本地保管。
- 如果需要重新构建完整音源目录，先在可信的原仓库用 git archive 从 23ae705 单独导出这五项至隔离目录，经人工审查后再使用。不要直接覆盖开发工作区。缺少原件时不要用构建脚本覆盖现有目录。
- 当前工作流不会直接部署 Cloudflare。build-catalog.yml 在 main 推送、定时或手动触发后可能提交目录更新。discover-sources.yml 定时或手动触发后可能把候选与审核记录推送到 main。不要在功能分支上手动运行该发现工作流。发布前单独核查 Cloudflare Workers Builds 与外部部署钩子。

## 影视中心第二阶段 · 2026-12-29

开发分支 feature/lumos-hub-v2。原设计稿、音乐接口和 0001 未改。仅本地执行 0002_movie_monitor.sql，未启用线上绑定。

### 运行

先关闭同目录预览以避免 Windows SQLite 锁冲突。新环境先 npm ci。项目使用 Python 3.12 和固定版本 JSON5 文本解析器，依赖装入忽略目录即可。

```powershell
python -m pip install --target .wrangler/movie-libs -r scripts/requirements-movies.txt
npm run db:local
python -B scripts/update_movies.py
python -B -m unittest discover -s tests -p test_movies.py
npm test
npm run dev
```

更新脚本使用本地 Wrangler CLI，固定 --local 与 .wrangler/v22，不接受远程模式。运行锁位于该目录。异常关机后先确认没有运行中的批次，再处理遗留锁。站点仅开放 GET /api/movies，支持 category 参数。更新后重新加载页面。

### 发现、检测和风险

- movie_policy.json 管理入口、公开复用规则、跨域允许列表及已确认风险摘要与域名。当前没有可靠的风险黑名单条目。GitHub 搜索使用匿名公共 API，按项目描述、许可和仓库状态筛选；README、仓库目录、Release、公开页面和配置引用继续发现候选。只在允许的站点和仓库范围内扩展，拒绝模糊订阅和鉴权链接。来源声明仍需在公开发布前核对。
- 单实例串行，单批最多 48 项，引用深度 2，每项最多新增 5 个引用。每日每份数据库预算 180 次请求，含 robots、重定向、重试和抽样。单次连接超时 7 秒，响应正文上限 1 MiB，重定向上限 3 次。遵循 robots、限制频率，对部分暂时错误重试一次。每跳校验 DNS 并固定实际连接 IP，HTTPS 校验证书。预算不足的项目留待后续批次。
- 配置只读文本。仅 HEAD 抽样一个公开接口，不播放，不运行外部脚本，不代理下载。passed 表示本轮所需检查完成；partial 表示结构已识别但接口未确认；failed 表示失败；unknown 表示无法完成判断。静态分析五级，medium/high 进入独立折叠组，风险证据包含规则和命中行。静态分析不能证明实际上传或绝对安全。
- movie_origins 保存原地址、来源、未分类原因和传输诊断。movie_monitor 记录当前状态，movie_checks 按北京时间每资源每日最后一次结果保留 30 天，movie_runs 记录任务。7 天连续失败隐藏，30 天归档，继续复检，恢复后显示。通过率仅统计明确检测结果，至少两天有实测延迟时才画图。原始地址保留参数与顺序，内容 SHA-256 用于合并镜像。
- 2026-12-29 23:03 北京时间第二批统计：17 个候选，确认 6 个，去重后 6 个。网站 3 个通过，直播列表 3 个部分可用。单元仓、多元仓、本地包均为 0。11 个无法确认分类，其中失败 4 个、未能继续检查 7 个。风险分组无真实命中，历史仅 1 天。测试样本没有写入预览库。

### 每日更新边界

.github/workflows/update-movies.yml 配置 19:30 UTC（次日北京时间 03:30）及手动触发，仅 main，串行、只读仓库权限。仅用 runner 本地 D1，Actions 缓存尽力保留跨批次状态。缓存丢失会导致历史重置，不能当作线上持久化。本工作流尚未推送、未在 GitHub 执行，不能更新线上站点或本机数据库。生产前需明确授权、备份真实 D1、核对库及迁移、配置最小权限凭据与受控写入、确认缓存和分支保护策略。

## 自动发现修复验收 · 2026-12-30

已修复完整响应读取、中文分类搜索、参数化分页和续查、候选阶段许可证硬筛选、共享域名熔断及新配置调度。提供公开页面、GitLab 和 Gitee 的可配置适配入口，后两者未实测。首次完整发现，之后增量发现，每周扩大扫描；Actions 缓存同时保留发现状态文件。所有写入仅本地 D1。

两批真实运行及独立分页证明见 reports/movie-discovery-repair.md。第二批结束后数据库 22 条，其中一个通用源码 ZIP 发布信息缺少影视配置证据，已保留为待确认并隐藏。当前正常列表 21 条，单元仓 1、多元仓 0、本地包 0、影视网站 9、直播源 11。不可把候选仓库数量当成有效资源数量。使用许可仍需核实。

使用 python -B scripts/update_movies.py --diagnostic 可启动本地诊断参数。详细逐页搜索及脱敏 URL 统计在 .wrangler/movie-diagnostics，断点在 .wrangler/movie-discovery-state.json。原 UI、音乐逻辑和独立备份没有改动。Git 工作区仍未暂存、提交或推送。

## Antigravity 接管与缺陷修复 · 2026-12-30

- 接管基线与独立备份已落地至 `本地独立备份目录/`（含源码快照 `Lumos-Hub-V2.2-takeover-20261230-131039.zip` 与本地 D1 SQLite 一致性备份），并创建长期规范文档 `GEMINI.md`。
- 新增可解释评分模块 `scripts/movie_scoring.py`（版本 `v2.0`）与重算脚本 `scripts/rescore_candidates.py`，区分 `scored` 与 `unscored`（缺元数据）。1189 个候选仓库重算并补充 40 个高潜力仓库公开元数据后：高相关 14、中相关 40、低相关 1、无关 37、未评分 1097。
- 修复 `movie_http.py`（支持 gzip/deflate 解压、仅对 `api.github.com` 附加环境变量 Token、修复 `allowed()` 限速时间戳累加、`sample_get` 轻量探活）、`movie_scan.py`（移除 `prefer_contents_api` 人为构造 `OSError`、修复 `reference` 队列饥饿、补充 `405/501` 回退 `sample_get`）、`movie_analysis.py`（放宽 `json5` 上限至 512KB、取消 Markdown 普通链接误判多仓、收紧 `site` 规则）、`movie_discovery.py`（接入评分与搜索预算上限）、`movie_policy.json`（领域锚点组合搜索词）及 `stop-movie-scan.ps1`（停止后清理运行锁）。
- 14 个真实高相关未扫描仓库专项测试（诊断文件 `.wrangler/movie-diagnostics/high20-20261230-131724.json`）：前 2 个仓库完成全流程并新增入库 5 条（`single` +2、`live` +2、`site` +1），后 12 个因匿名 GitHub API 每小时 60 次配额耗尽返回 `http_403`（未误标已扫描）。
- 启用 `GITHUB_TOKEN`（Core 5000/小时、Search 30/分钟）后完成两轮高相关扫描及 1189 个候选仓库全量元数据补充与重算（[rescore-summary.json](LOCAL_REPORT)）：
  - 候选池分布（已评分 `751`，未评分 `438`）：高相关 `28`、中相关 `48`、低相关 `11`、无关 `664`；请求成功率 `93.6%`，GitHub API 剩余额度 `3881`。
  - 第一轮补扫 12 个高相关仓库净增 `31` 条（`single +15`、`live +11`、`site +4`、`multi +1`）；第二轮扫描新发现的 12 个高相关仓库（`.wrangler/movie-diagnostics/high20-20261230-134633.json`）净增 `14` 条（`single +6`、`live +6`、`multi +2`）。
  - 当前本地 D1 共 `84` 条记录（`live: 30`, `single: 28`, `site: 16`, `multi: 9`, `local: 1`），正常可见 `77` 条（`live: 30`, `single: 25`, `site: 16`, `multi: 6`），`/api/movies` 与网页展示一致。

## 第六阶段 · 公开资源发现

- AI 与 VPN 复用静态 HTML、RSS/Atom、GitHub 公开仓库元数据和公开索引标题解析。索引导入是可选的离线补充，独立于自动轮换搜索。不得把索引线索计为已核实权益。
- AI 使用同一个独立 SQLite 文件重复运行 scripts/update_ai_benefits.py --db .wrangler/ai-stage.sqlite。使用 --index 指向本地公开搜索结果 JSON 数组，仅解析 title 与 url。优先发现新来源，同时轮换已有资料。核验通过的权益进入暂存 ai_benefits，未确认的链接留在 ai_queue。多次明确失效时保留历史。禁止上传队列或原始文件。
- VPN 仍按 UTC 日 80 次请求。scripts/update_vpn.py --queue-only --index 文件 可在默认暂存库仅导入线索，不发起网络请求。导入前先保护现有暂存库。
- 本地受非公网 DNS 限制。GitHub Actions 未推送。本地暂存与正式 D1 不自动同步，独立云端连续运行仍需持久存储。未改动页面或启用定时任务。
