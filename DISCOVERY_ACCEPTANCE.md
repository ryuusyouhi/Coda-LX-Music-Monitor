# 公开发现隔离验收

只在 test/vpn-cloud-v3 手动验收。工作流必须先被 GitHub 默认分支识别，测试分支推送还会触发现有 vpn-isolated.yml。不要重复分配配额。

本地运行 python -B scripts/discovery_acceptance.py，默认仅预检 DNS 和检查隔离库。传入 --ai-budget 和 --vpn-budget 时只填当日 UTC 剩余额度，分别不超过 60、80。各环境没有共享账本，无法核对时保持 0。每次运行前核算其余任务占用。相同本地目录可继续使用 SQLite 账本，云端使用一次性空库。

A1–A9 对应 ai_discovery.CHANNELS 顺序，V1–V8 对应 vpn_pipeline.LIB 渠道前八项。resolution 记录 DNS 安全预检，http 为空表示无目标 HTTP 状态。relevant 仅是正文主题和福利词共现。candidates 为本轮关联的不同 URL，new_issuers 为可直接归因的新增主体域名。跨源不可相加。raw_matches 是进入队列的新增及重复匹配次数。candidate_types 仅指线索，benefits 和 services 才是自动新增。预置规则不能算入。

只上传 summary.json，不上传数据库或原文。Artifact 仅用于审计，Cache 不作恢复依据。建议经授权后在独立免费 D1 测试库验证按来源和规范 URL 唯一约束、每日 UTC 原子预留请求、按版本条件提交游标、追加证据历史及唯一运行 ID。中断不退还可能已消耗的请求。失败保留上一代，定期离线导出并演练恢复。不向公开工作流注入正式凭据。
