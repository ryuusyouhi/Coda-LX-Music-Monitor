# VPN 第四阶段隔离测试

仅在 test/vpn-cloud-v3 运行 vpn-isolated.yml。没有定时触发，不使用生产凭据。默认一次性 SQLite，只有汇总 JSON 可以作为公开 Artifact。

## 独立私有测试桶

须另行授权。关闭公开访问，限制密钥仅能列举、读取和写入独立测试桶。名称格式为 lumos-vpn-test- 后接 3 至 40 个小写字母、数字或连字符。桶名检查不能代替权限隔离。

- 测试专用 Secrets 为 VPN_TEST_KEY 和 VPN_TEST_SECRET。仅恢复和保存步骤引用。
- 设置 VPN_TEST_ENDPOINT（R2 账户 HTTPS 端点）、VPN_TEST_BUCKET、VPN_TEST_STORAGE=enabled。
- 首次空桶显式指定 VPN_TEST_BOOTSTRAP=yes 或手动输入 bootstrap。完成后立即撤销首次初始化变量。工作流没有进入默认分支时使用授权的测试分支推送触发。
- 并发组只允许一个写入器。每次生成带 UTC 时间和 SHA-256 的独立对象。检查完整性、外键、核心表数量和旧版本基线。损坏时停止，不覆盖原库。可在隔离目录核验以前的有效快照，恢复至新测试桶再切换配置。哈希不能证明来源可信。监控存储用量，避免无期限积累。
- 失败退出尝试保存已提交的采集进度。宿主机中断或强制取消只能恢复到最后一次成功上传的版本。UTC 每天 80 次预算依赖同一数据库，完全独立的冷启动实例之间不共享预算。
- prior_pending 包括未到期任务。attempted 是处理候选数，allocation 是底层请求消耗。verified 计通过证据核验的候选，automatic_services 和 automatic_benefits 才是自动新增记录。
- 使用 Python 3.12。执行 python -B -W error::ResourceWarning -m unittest discover -s tests -p "test_vpn*.py" 及 python -B -W error::ResourceWarning tests/vpn_catalog_test.py。778 条导入和两轮官网响应均为隔离测试样本。云端不得使用 --local。
