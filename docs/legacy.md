# CVW-Bench

已验证的 ChainMaker WASM VM 实验入口。测试口径沿用原实验，不在本仓库重新定义。

## Step 53-G：单 VM 正确性与采集

[`step53-g-repair/`](../step53-g-repair/) 原样提取自 CVW-Experiments 的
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

运行脚本会创建独立输出目录，并校验原实验的依赖和资源限制。

## Step 51：四节点 smoke 和性能统计

[`step51-four-node/`](../step51-four-node/) 原样提取自 CVW-Experiments 的
`step-51-f3-cow-integration/p3-selected/matrix/unified/payload-arena/adapters/`。
P3 上用已有的冻结 `payload-arena` 构件组装临时包；`native/` 使用同一文件系统
的硬链接，使节点映射路径与 runner 校验一致。命令只运行 1 个方法的 12 笔 smoke，
不运行 37 方法正式矩阵：

```bash
pack="$HOME/research/workspace/infra011-f4-pack-02"
old="$HOME/research/data/step-51/revalidation-01/unified/payload-arena"
mkdir -p "$pack/adapters"
cp -a step51-four-node/. "$pack/adapters/"
cp -al "$old/native" "$pack/native"
for name in bin config-template guest inputs; do ln -s "$old/$name" "$pack/$name"; done
STEP51_VARIANT=F4 CM_CVW_STEP51_TRACE=0 python3 -B "$pack/adapters/run_series.py" node \
  --out "$HOME/research/data/infra-011/step51-f4-node-02" \
  --vm-gib 4 --node-gib 15 --total-gib 50 --floor-gib 20 \
  --method-only erc721.ownerOf --smoke-only
```

正式结果应记录代码 Commit、构件 SHA、参数、计时口径和四节点收据校验结果。
