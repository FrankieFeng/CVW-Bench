# CVW-Bench

已验证的 ChainMaker WASM VM 实验入口。测试口径沿用原实验，不在本仓库重新定义。

## Step 53-G：单 VM 正确性与采集

[`step53-g-repair/`](step53-g-repair/) 原样提取自 CVW-Experiments 的
`step-53-f4-optimization/p3-selected/step-53-f4-profile/G-P0-BULK-COMBO/G-REPAIR-01/code/`。
`test_collector.py` 校验收据、实例生命周期和异常退出；`smoke.py` 使用原实验的
10 笔 frozen fixture，在 P3 核对 Host ELF、Native 和 Guest 的 SHA-256，再运行四个
单 VM smoke cell。历史日志复算入口为 `replay.py`。

```bash
python3 -B -m unittest discover -s step53-g-repair -p 'test_*.py' -v
python3 -B step53-g-repair/smoke.py \
  /home/wssy/cvw-step53-followups-20261202/step-53-f4-profile/G-P0-BULK-COMBO \
  /home/wssy/research/data/infra-011/step53-g-smoke-01
```

运行脚本会创建独立输出目录，并校验原实验的依赖和资源限制。四节点测试仍使用
CVW 中现有的 Step 51/53 节点入口；本仓库当前没有单独验证过的统一四节点 runner。
正式结果应记录代码 Commit、构件 SHA、参数、计时口径和收据校验结果。
