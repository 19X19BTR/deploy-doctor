# 交付前环境自检（deploy-doctor）

[![CI](https://github.com/19X19BTR/deploy-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/19X19BTR/deploy-doctor/actions/workflows/ci.yml) [![Python](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/downloads/) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

到客户现场部署，最耗时间的事通常不是装软件，而是**发现环境跟文档里写的不一样**：内存只有 1G、8080 端口被老系统占着、SELinux 是 Enforcing、DNS 解析不了外网、`curl` 都没装。

这个工具就是到场第一件事：一条命令出体检报告，把「能不能部署」变成一张表。

## 效果（这是真跑我本机）

```bash
$ python -m deploy_doctor --ports 80,443,47001
环境自检结果
==============================================
  ! 操作系统       Darwin 25.6.0（没有 /etc/os-release，可能是 macOS 或精简镜像）
      → 确认客户环境是否为你支持的系统版本；不支持的系统要在交付前和客户确认
  ✓ CPU 架构     arm64
  ✓ 内存         16.0 GB
  ✓ 磁盘空间       / 剩余 159.8 GB（总 460.4 GB）
  ✓ Python 版本  Python 3.12.14
  ! 主机名        TangRd.local（非 FQDN）
      → 部分中间件/证书要求 FQDN，必要时改 /etc/hostname 和 /etc/hosts
  ✓ 时区         CST
  ✓ 防火墙        未检测到 ufw/firewalld/SELinux Enforcing
  ✓ 端口占用       80, 443, 47001 均可用
  ✓ DNS 解析     www.baidu.com → 183.2.172.177
  ✓ 目录可写       /tmp 可写
  ✓ 必需工具       curl, git
  ! 可选工具       缺少：ss
==============================================
通过 12 项｜注意 2 项｜阻塞 0 项
结论：可以部署，但注意上述告警项
```

## 检查项

| 检查 | 判失败的条件 | 为什么要查 |
|---|---|---|
| 操作系统 | — | 发行版+内核，确认在你的支持列表里 |
| CPU 架构 | — | arm64 机器上跑 amd64 二进制是最常见的"能装不能跑" |
| 内存 | < 2 GB | 数据节点/中间件跑不动，或 OOM |
| 磁盘空间 | 剩余 < 10 GB | 日志和备份写满盘是线上事故头号原因 |
| Python 版本 | < 3.8 | 交付脚本常见依赖 |
| 主机名 | — | 非 FQDN 会影响证书、Kerberos、某些中间件 |
| 时区 | — | UTC vs Asia/Shanghai，日志对时最容易扯皮 |
| 防火墙 / SELinux | — | Enforcing 状态常导致文件/端口权限问题 |
| 容器环境 | — | 有没有 Docker/kubectl，决定用哪种部署方式 |
| **端口占用** | 端口已被占用 | 部署到一半发现 8080 被占，是最常见的翻车点 |
| DNS 解析 | 解析失败 | 客户内网常限制外网 DNS，装依赖时会卡死 |
| 目录可写 | 写不进 | 真的写一个临时文件验证，比看权限位靠谱 |
| 必需工具 | 缺 curl/git | 没有 curl 连安装包都下不了 |

## 用法

```bash
# 最简
python -m deploy_doctor

# 检查特定端口（部署方案里要用的那些）
python -m deploy_doctor --ports 80,443,8080,3306

# 生成交付邮件里要附的报告
python -m deploy_doctor --ports 8080 --md env-report.md --json env-report.json

# 只看结论（塞进部署脚本用）
python -m deploy_doctor --quiet
```

| 参数 | 说明 |
|---|---|
| `--ports` | 要检查占用的端口，逗号分隔（中文逗号也认） |
| `--disk` | 检查哪个路径的空间，默认 `/` |
| `--md` / `--json` | 输出 Markdown 报告 / JSON 结果 |
| `--quiet` | 只打结论 |

## 退出码当闸门用

有阻塞项时退出码是 **1**，可以直接塞进部署脚本：

```bash
python -m deploy_doctor --ports 8080 --quiet || { echo "环境不合格，停止部署"; exit 1; }
```

## 最小示例

[`examples/`](examples/) 里有一个最小可跑示例：改 `examples/minimal.env` 的端口和磁盘路径，然后

```bash
bash examples/minimal.sh
```

会在 `examples/out/` 生成 Markdown + JSON 报告，退出码还能直接当部署闸门用。

## 三条设计取舍

1. **只读**：不装包、不改防火墙、不动 SELinux。客户的机器你不该随手改，工具只负责"告诉你哪儿不对"。
2. **不知道 ≠ 没问题**：拿不到信息一律记「注意」而不是「通过」。比如 macOS 上读不到 `/proc/meminfo`，就用 `sysconf` 兜底；连兜底都失败就记 warning 让你手动确认。
3. **跨平台能跑**：Linux 是主战场，但 macOS 上也能跑（方便你在自己电脑先自检一遍再上客户机）。

## 测试

```bash
python -m unittest discover -s tests -t .
```

31 个用例，零依赖：

- **解析函数**：`/etc/os-release`、`/proc/meminfo`、版本号、字节格式化
- **报告**：统计、退出码（只有 warn 不算失败）、三种渲染格式
- **检查项**：内存不足/充足、磁盘不存在、Python 版本过低、端口真占用（起一个 socket 测）、目录不可写（`/proc`）、缺工具、SELinux Enforcing、DNS 失败
- 全部用 `mock` 隔离环境，跑测试不需要真的把内存用光

## 已知限制

- 只做本机检查，不探测远程主机（远程要用 SSH + 这个工具包，暂未实现）
- 不检查中间件版本（MySQL/Redis 等），因为这强依赖具体交付方案
- CPU 负载、IO 性能没有纳入（需要采样窗口，跑起来会变慢）

## License

MIT
