# 构件与结果边界

common/smoke.sha256 是本入口的 F4 运行清单。single-vm 和 four-node 分别读取收据与 verification.json。旧 Step53 collector 与 Step51 runner 保持原状。

维护者完整仓库另有 common/registry.json 和 common/identity.py，依据 BENCHMARK-01 冻结记录离线核验 Step54。共享冒烟包不提供研究构件或内部注册表。内部命令为 python3 common/identity.py single-vm record.json 或将层名换为 four-node。输入字段 version、elf、native、env，摘要使用完整小写 SHA256，env 使用运行时字符串字典。未知或误标返回非零。只识别登记组合，不代表 Guest、签名、正确性或新构件自动准入。

原版 F6 使用共享冻结 ELF 的 Fresh 异步配置，无 K 覆盖。F7 可配置构件 K=1 时归 F7-K1，禁止标成 F6。K=64 的 F7 与 C 组需区分。旧表不覆盖。仅有标签和缺少运行证据的记录保持 UNKNOWN。
