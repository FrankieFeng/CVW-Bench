# 指标
单 VM Invoke TPS = 100×10⁹/Σinvoke_ns，跨批算术平均。四节点 VM-log TPS = original_rows×10⁹/window_ns，使用所有节点最早开始至最晚结束，包含重执行。extra 是同节点同交易附加执行次数。commit 为成功落账率，e2e_p95 单位毫秒。CMC 自报值见 cmc.raw。summary.csv 每批一行，summary.md 供速读。失败 NA 不纳入均值。
