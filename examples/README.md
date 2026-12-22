# examples

最小可跑示例：`minimal.env` 是配置，`minimal.sh` 负责执行。

```bash
# 在仓库根目录
bash examples/minimal.sh
```

它会按 `minimal.env` 里的端口和磁盘路径跑一遍自检，并在 `examples/out/` 生成：

- `env-report.md`：交付邮件里附的 Markdown 报告
- `env-report.json`：给脚本消费的 JSON 结果

改端口 / 磁盘路径只改 `minimal.env` 里那三行就行。

退出码与 deploy-doctor 一致：全部通过（或只有注意项）返回 0，有阻塞项返回 1，
所以这个脚本也可以直接当部署闸门：

```bash
bash examples/minimal.sh || { echo "环境不合格，停止部署"; exit 1; }
```
