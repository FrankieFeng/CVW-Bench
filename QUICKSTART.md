# 最短路径
1. Linux amd64、Python 3.11+、PyYAML、iproute2、util-linux、glibc、cgroup v2、可读 /proc。独占测试机，建议至少 90 GiB 可用内存、50 GiB 可用磁盘。普通用户，禁用 Python 优化模式。准备链 2.4.0 的兼容测试包，结构见 examples/layout.txt。没有授权工具包请向维护者取得，不能仅靠本源码包启动。
2. 将自己的节点可执行文件放在 kit/chainmaker，动态库放在 kit/native/libwasmer.so。首次注册前独立核验来源。每种构件组合单独建 kit，注册文件不可覆盖。
3. 在解包根执行以下命令。每次自动启动四节点、部署、初始化、发送、核账及停止。
```bash
set -eu
umask 077
./bench four-node --pack kit --register
./bench four-node --pack kit --validate-only
./bench four-node --pack kit --smoke --out check01
./bench four-node --pack kit --run --out owner01
cat owner01/summary.md
```
4. 只读 PASS 行 VM-log TPS。另一终端执行 `./bench four-node --stop --out owner01` 请求在当前批排空结束后退出。紧急时在前台按 Ctrl+C，核查本次节点 PID。保留失败现场和必需证据，确认无进程后按本地规定清理本次输出目录，禁止沿符号链接清理外部构件。输出包含认证资料，不可转发。
