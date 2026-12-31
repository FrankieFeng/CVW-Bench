# 常见问题
- artifact mismatch 请比对 lock.json 和实际构件，不要覆盖锁。注册只锁定文件，不能证明实现正确。
- 无法启动先查端口、ss、模板、库 ABI、可用内存及 driver.log。validate-only 不能替代实跑。
- 发压失败查看 invoke.stderr.log 与 cmc.raw。无新块120秒会中止发送阶段。Gas 或账本异常保留网络目录，禁止按吞吐挑选成功批。
- 断点必须使用同一组参数与输出目录，传 --resume。运行时保持 kit 只读。
