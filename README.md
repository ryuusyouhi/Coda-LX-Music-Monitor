# Lumos Hub

四中心本地候选版，浏览器端为原生 ES 模块。Worker 处理只读查询及音乐静态检测。音乐数据在 web/data，影视、AI 和 VPN 共享 MOVIES_DB 绑定，使用不同业务表。旧版页面仅归档在 legacy/web。

## Windows 首次启动

使用 Node 26、npm、Python 3.12 和 Git for Windows。以下仅适用于新目录和空库。

```powershell
npm ci
python -m pip install -r scripts/requirements-movies.txt
npm run db:local
npm run dev
```

打开 [本地页面](http://localhost:8788)。本地 Wrangler 状态位于 .wrangler/v22。空库迁移只提供三条 AI 初始资料，不附带私有历史。已有数据库先按下文备份，禁止直接重放 SQL。

## 保护与恢复

在无人写入的维护窗口停止 Wrangler 和扫描进程。运行 `python scripts/catalog_snapshot.py`，将生成带 UTC 时间的 backups 子目录，包含一致性数据库、已有的 VPN 暂存库、影视队列及 SHA-256 清单。目录包含私有数据，切勿公开。保留多代快照，并自行保管独立的加密离线副本。定期核对清单及恢复演练，不依赖 Actions Cache。

恢复时使用新的输出文件名。将下方 SNAPSHOT 替换为实际快照目录。

```powershell
python scripts/local_catalog.py .wrangler/restored.sqlite --from-db backups/SNAPSHOT/hub.sqlite --migrate
```

该命令向新文件重建当前表结构、复制业务数据并核查行指纹和外键。它拒绝覆盖已存在的文件。省略 --migrate 可生成原样副本。新建测试目录中运行 npm run db:local，再停止服务，核实该目录本地 D1 数据库位置。仅在独立、已备份、无写入的环境切换到恢复文件，勿混用旧 WAL。恢复队列时将同一批快照的 movie-discovery-state.json 和 vpn-stage.sqlite 放入新环境的 .wrangler。旧库和原始快照始终保留。不要直接替换运行中的数据库。

## 更新与安全

- 影视用 python scripts/update_movies.py --status 查看进度。停止本地服务器后再执行 --mode daily。Windows 后台入口 start-movie-scan.ps1 会先做快照。
- AI 用 python scripts/update_ai_benefits.py --db .wrangler/ai-stage.sqlite 做独立核验。未确认结果留待复核。
- VPN 用 python scripts/update_vpn.py --offline 初始化独立暂存，再运行不带参数的脚本采集。--local 仅限停止服务后的受控本地操作。正式同步默认关闭。
- 媒体检测仅允许有明确测试权限的公开地址。FFMPEG_BIN 可指向可信安装的绝对目录。含查询参数、加密、字节范围及不支持的播放列表会被拒绝。单样本不代表整源。
- 生产模板 wrangler.production.example.json 不能直接使用。正式配置、数据库绑定及部署必须另行审批。测试分支 test/vpn-cloud-v3 的隔离任务会在推送时触发。禁止无授权推送或启用变量开关。

## 验证

运行 npm test、python -B -m unittest discover -s tests -p "test_*.py" 及 python -B tests/vpn_catalog_test.py。媒体测试需可信 FFmpeg、FFprobe。Windows 的 MEDIA_TEST_BASH 指向 Git for Windows 的 Bash 或兼容 sh。报告中区分跳过、离线模拟和真实网络结果。

## 版本记录

v2.3.0-rc.1 整理四中心、13 项迁移、受控媒体解码、资料核验、备份恢复和最小权限工作流。此标签代表本地候选版本，未发布到云端。
