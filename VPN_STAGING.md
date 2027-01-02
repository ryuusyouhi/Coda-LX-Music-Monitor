# VPN 第五阶段隔离测试

仅在 test/vpn-cloud-v3 运行 vpn-isolated.yml。没有定时触发，不使用生产凭据。默认一次性 SQLite，只有汇总 JSON 可以作为公开 Artifact。

## 独立私有测试桶

须另行授权。关闭公开访问，限制密钥仅能列举、读取和写入独立测试桶。名称格式为 lumos-vpn-test- 后接 3 至 40 个小写字母、数字或连字符。桶名检查不能代替权限隔离。

- 测试专用 Secrets 为 VPN_TEST_KEY 和 VPN_TEST_SECRET。仅恢复和保存步骤引用。
- 设置 VPN_TEST_ENDPOINT（R2 账户 HTTPS 端点）、VPN_TEST_BUCKET、VPN_TEST_STORAGE=enabled。
- 首次空桶显式指定 VPN_TEST_BOOTSTRAP=yes 或手动输入 bootstrap。完成后立即撤销首次初始化变量。工作流没有进入默认分支时使用授权的测试分支推送触发。
- 并发组只允许一个写入器。每次创建带随机标识和 SHA-256 的私有数据对象，回读验证后按代号原子创建清单。检查完整性、外键、核心表数量和旧版本基线。损坏时停止，不覆盖原库。可在隔离目录核验以前的有效快照，恢复至新测试桶再切换配置。哈希不能证明来源可信。监控存储用量，避免无期限积累。
- 失败退出尝试保存已提交的采集进度。宿主机中断或强制取消只能恢复到最后一次成功上传的版本。UTC 每天 80 次预算依赖同一数据库，完全独立的冷启动实例之间不共享预算。
- prior_pending 包括未到期任务。attempted 是处理候选数，allocation 是底层请求消耗。verified 计通过证据核验的候选，automatic_services 和 automatic_benefits 才是自动新增记录。
- 使用 Python 3.12。执行 python -B -W error::ResourceWarning -m unittest discover -s tests -p "test_vpn*.py" 及 python -B -W error::ResourceWarning tests/vpn_catalog_test.py。778 条导入和两轮官网响应均为隔离测试样本。云端不得使用 --local。


## 第五阶段 P0 恢复规则

- 保留原有 URL 主键及所有业务表。保存和恢复时只迁移独立副本。暂存库版本记录在 vpn_stage_version，版本 1 的 vpn_candidate_ids 使用已保存的 URL 原文生成 SHA-256。它只用于标识，不能用于隐藏私人信息。新发现的 URL 最迟在保存时补齐 ID。
- v4 快照仍可读。v5 每代只允许一个清单，清单引用 data- 开头的数据文件。两个写入者争用同一代时必须有一个失败，失败方重新恢复并重做任务，不可强制覆盖。历史版本写入器不能与新版混用。
- 校验最新清单和数据对象。若损坏，停止运行并保留原库，不自动回退。人工恢复时把经过核对的上一代清单和对应数据对象一起复制至独立空目录。未发布的孤立数据文件不参与恢复，仍需私密保管。本阶段不自动清理历史对象。
- 隔离工作流已经通过 test_vpn*.py 自动发现跨进程和并发测试。测试仅使用临时目录。没有持久存储时真实托管运行器仍会冷启动，不能从汇总报告重建历史候选。禁止上传临时库或将其加入公开缓存。
