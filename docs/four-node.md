# 四节点
使用本机隔离的四套配置。chain1，LibP2P，consensus.type=1，四个种子按组织编号排列，节点 ID 与创世一致，容量1000，默认 gas_price 0.1，双向 TLS。原模板端口 21301–4、22301–4，运行时回环 21501–4、22501–4。关闭 monitor、pprof、Go 与 Java VM。自备 CA、节点身份、各组织 client1 与首组织 admin1 签名和 TLS 文件。使用单独的测试证书。
真实 CMC 经本机12301代理至22501，每节点4P，20线程各1000笔、20ms间隔、爬坡5秒。示例小批
```bash
./bench four-node --pack kit --run --contract erc721 --method ownerOf,balanceOf --count 200 --threads 10 --interval 20 --out pair
```
总数须整除线程数。--method all 选择37项，含高风险用例，未经资源评估禁止整跑。--batches 指定每方法批次。加 --resume 仅跳过相同计划已通过批，先归档并移走自己创建的 STOP 标志。每批新目录，driver.log、cmc.raw、ids、acks、pool、admission.json、verification.json 和网络日志保留。不要并行占用端口。
可用 --chainmaker 文件 --native 文件 --wasm 目录 --certs 配置模板根目录覆盖，注册和运行保持一致。默认沿用复用基线环境，用户节点须兼容运行器的映射、日志及池检查。动态方法按请求顺序重签，旧代理固定20000项，其他规模须用支持 COUNT 的版本。approve 先授权。大输入可能 OOM，需外部限额。不要绕过拒绝。
