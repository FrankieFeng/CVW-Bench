# 单 VM
使用 kit 的 vm-test、native、guest、inputs。测试程序须支持 verifier、BENCH_RECEIPT、VM_ONLY_SHUTDOWN，并提供原协议的夹具及清单接口。--vm-test 可换外部程序。每批独立进程，GOMAXPROCS=2、GOGC=100，串行100笔无间隔，默认5批。按本机选择可选 --cpu 0-3。--count、--interval、--threads 仅适用四节点。
```bash
./bench single-vm --pack kit --register
./bench single-vm --pack kit --run --method erc721.ownerOf --batches 5 --out vm01
```
逐批核对唯一交易、排空及相对首个通过批的 Gas、返回值、RWSet、前后状态。首批自参照无法发现一致性错误，优化版还需与可信基线的 signature.json 对照。
