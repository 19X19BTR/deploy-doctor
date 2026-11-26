"""环境检查项。

每项检查返回一个 CheckResult：状态（ok/warn/fail）+ 实测值 + 修复建议。
设计原则：
- 只读，不改机器（唯一例外是往临时目录写一个文件验证权限，写完立即删）
- 拿不到信息就记 warn，不记 ok——「不知道」和「没问题」必须区分开
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

OK, WARN, FAIL = "ok", "warn", "fail"

# 强烈建议存在的命令行工具
REQUIRED_TOOLS = ["curl", "git"]
# 可选但常用的
OPTIONAL_TOOLS = ["rsync", "openssl", "tar", "unzip", "netstat", "ss"]


@dataclass
class CheckResult:
    name: str
    status: str          # ok / warn / fail
    detail: str          # 实测到什么
    fix: str = ""        # 不通过时怎么修
    required: bool = True

    @property
    def emoji(self) -> str:
        return {"ok": "✓", "warn": "!", "fail": "✗"}.get(self.status, "·")


@dataclass
class Report:
    results: list[CheckResult] = field(default_factory=list)

    @property
    def fails(self) -> list[CheckResult]:
        return [r for r in self.results if r.status == FAIL]

    @property
    def warns(self) -> list[CheckResult]:
        return [r for r in self.results if r.status == WARN]

    @property
    def ok_count(self) -> int:
        return sum(1 for r in self.results if r.status == OK)

    @property
    def exit_code(self) -> int:
        """有阻塞项就返回 1，方便塞进 CI 或部署脚本做闸门。"""
        return 1 if self.fails else 0

    def add(self, result: CheckResult) -> None:
        self.results.append(result)


# ---------------- 纯函数：可单测 ----------------
def human_bytes(num: float) -> str:
    """15461882265 → '14.4 GB'"""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0:
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024.0
    return f"{num:.1f} PB"


def parse_os_release(text: str) -> dict[str, str]:
    """解析 /etc/os-release。"""
    info: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        info[key.strip()] = value.strip().strip('"')
    return info


def parse_meminfo(text: str) -> dict[str, int]:
    """解析 /proc/meminfo，返回 kB 数值。"""
    values: dict[str, int] = {}
    for line in (text or "").splitlines():
        match = re.match(r"(\w+):\s+(\d+)\s*kB", line)
        if match:
            values[match.group(1)] = int(match.group(2))
    return values


def version_tuple(text: str) -> tuple[int, ...]:
    """'22.04' / '5.15.0-91-generic' → 可比较的元组。"""
    numbers = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in numbers[:4]) if numbers else ()


# ---------------- 基础信息 ----------------
def check_os() -> CheckResult:
    os_release = Path("/etc/os-release")
    if os_release.exists():
        info = parse_os_release(os_release.read_text(errors="ignore"))
        name = info.get("PRETTY_NAME") or info.get("NAME") or "未知发行版"
        return CheckResult("操作系统", OK, f"{name}｜内核 {platform.release()}")
    return CheckResult(
        "操作系统", WARN,
        f"{platform.system()} {platform.release()}（没有 /etc/os-release，可能是 macOS 或精简镜像）",
        "确认客户环境是否为你支持的系统版本；不支持的系统要在交付前和客户确认",
    )


def check_arch() -> CheckResult:
    machine = platform.machine()
    supported = {"x86_64", "amd64", "aarch64", "arm64"}
    if machine.lower() in supported:
        return CheckResult("CPU 架构", OK, machine)
    return CheckResult("CPU 架构", WARN, machine,
                       "非主流架构，确认你的交付包有没有对应架构的二进制/镜像")


def check_memory(min_gb: float = 2.0) -> CheckResult:
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        values = parse_meminfo(meminfo.read_text(errors="ignore"))
        total_kb = values.get("MemTotal", 0)
        total_gb = total_kb / 1024 / 1024
    else:
        # macOS: 用 sysconf
        try:
            total_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
        except (ValueError, OSError):
            return CheckResult("内存", WARN, "读不到内存信息", "手动确认可用内存是否满足最低要求")

    detail = f"{total_gb:.1f} GB"
    if total_gb < min_gb:
        return CheckResult("内存", FAIL, detail,
                           f"低于最低要求 {min_gb:.0f} GB，建议扩容或调整部署方案", required=True)
    if total_gb < min_gb * 2:
        return CheckResult("内存", WARN, detail, f"低于建议值 {min_gb * 2:.0f} GB，注意并发和缓存")
    return CheckResult("内存", OK, detail)


def check_disk(path: str = "/", min_gb: float = 10.0) -> CheckResult:
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return CheckResult("磁盘空间", WARN, f"读不到 {path}：{exc}", "手动检查挂载情况")
    free_gb = usage.free / 1024 ** 3
    detail = f"{path} 剩余 {human_bytes(usage.free)}（总 {human_bytes(usage.total)}）"
    if free_gb < min_gb:
        return CheckResult("磁盘空间", FAIL, detail,
                           f"低于最低要求 {min_gb:.0f} GB，日志和备份会写满磁盘")
    if free_gb < min_gb * 3:
        return CheckResult("磁盘空间", WARN, detail, "空间偏紧，建议清理或挂载新盘")
    return CheckResult("磁盘空间", OK, detail)


def check_python(min_version: tuple[int, ...] = (3, 8)) -> CheckResult:
    current = sys.version_info[:3]
    detail = f"Python {current[0]}.{current[1]}.{current[2]}"
    if current[:len(min_version)] < min_version:
        return CheckResult("Python 版本", FAIL, detail,
                           f"低于最低要求 {'.'.join(map(str, min_version))}")
    return CheckResult("Python 版本", OK, detail)


def check_ports(ports: list[int]) -> CheckResult:
    """检查端口是否已被占用——部署前最常见的冲突来源。"""
    if not ports:
        return CheckResult("端口占用", OK, "未指定要检查的端口")

    busy = []
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("0.0.0.0", port))
            except OSError:
                busy.append(port)
    if busy:
        return CheckResult("端口占用", FAIL,
                           f"以下端口已被占用：{', '.join(map(str, busy))}",
                           "先查是谁占的：ss -lntp | grep 端口；确认能否换端口或停掉旧服务")
    return CheckResult("端口占用", OK, f"{', '.join(map(str, ports))} 均可用")


def check_dns(host: str = "www.baidu.com", timeout: float = 3.0) -> CheckResult:
    socket.setdefaulttimeout(timeout)
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        return CheckResult("DNS 解析", FAIL, f"{host} 解析失败：{exc}",
                           "检查 /etc/resolv.conf，或确认客户网络是否限制了外网 DNS")
    finally:
        socket.setdefaulttimeout(None)
    addresses = sorted({info[4][0] for info in infos})[:3]
    return CheckResult("DNS 解析", OK, f"{host} → {', '.join(addresses)}")


def check_writable(path: str = "/tmp") -> CheckResult:
    """真的写一个临时文件，比看权限位靠谱。"""
    probe = Path(path) / ".deploy_doctor_probe"
    try:
        probe.write_text("probe", encoding="utf-8")
        probe.unlink()
        return CheckResult("目录可写", OK, f"{path} 可写")
    except OSError as exc:
        return CheckResult("目录可写", FAIL, f"{path} 不可写：{exc}",
                           "确认运行账号的权限，或换到有权限的目录")


def check_tools(required: list[str] | None = None) -> list[CheckResult]:
    required = required or REQUIRED_TOOLS
    results = []
    missing = [tool for tool in required if shutil.which(tool) is None]
    if missing:
        results.append(CheckResult("必需工具", FAIL, f"缺少：{', '.join(missing)}",
                                   "安装后再部署：" + " ".join(f"apt install -y {t}" for t in missing)))
    else:
        results.append(CheckResult("必需工具", OK, ", ".join(required)))

    missing_opt = [tool for tool in OPTIONAL_TOOLS if shutil.which(tool) is None]
    if missing_opt:
        results.append(CheckResult("可选工具", WARN, f"缺少：{', '.join(missing_opt)}",
                                   "不影响部署，但排障时可能用到"))
    else:
        results.append(CheckResult("可选工具", OK, ", ".join(OPTIONAL_TOOLS)))
    return results


def check_firewall() -> CheckResult:
    """只读探测，不改规则。"""
    if shutil.which("getenforce"):
        try:
            status = subprocess.run(["getenforce"], capture_output=True, text=True, timeout=3)
        except (subprocess.SubprocessError, OSError):
            status = None
        if status and status.stdout.strip().lower() == "enforcing":
            return CheckResult("SELinux", WARN, "SELinux Enforcing",
                               "SELinux 常导致文件/端口权限问题，部署前确认策略或临时设 permissive")
    for tool, label in (("ufw", "ufw"), ("firewall-cmd", "firewalld")):
        if shutil.which(tool):
            return CheckResult("防火墙", WARN, f"检测到 {label}",
                               f"确认已放行服务端口，例如 ufw allow 8080 或 firewall-cmd --add-port=8080/tcp")
    return CheckResult("防火墙", OK, "未检测到 ufw/firewalld/SELinux Enforcing")


def check_container() -> CheckResult:
    """有 Docker/K8s 就给出版本，没有也不算问题。"""
    found = []
    if shutil.which("docker"):
        try:
            out = subprocess.run(["docker", "--version"], capture_output=True, text=True, timeout=3)
            found.append(out.stdout.strip() or "docker")
        except (subprocess.SubprocessError, OSError):
            found.append("docker（版本读取失败）")
    if shutil.which("kubectl"):
        found.append("kubectl")
    if found:
        return CheckResult("容器环境", OK, "；".join(found))
    return CheckResult("容器环境", OK, "未安装 Docker/K8s（如需容器化部署要提前装）")


def check_hostname() -> CheckResult:
    hostname = socket.gethostname()
    try:
        fqdn = socket.getfqdn()
    except OSError:
        fqdn = hostname
    # macOS 上 getfqdn 常返回 1.0.0.127.in-addr.arpa 这种反向解析结果，不能算 FQDN
    if fqdn == hostname or "." not in fqdn or "in-addr.arpa" in fqdn:
        return CheckResult("主机名", WARN, f"{hostname}（非 FQDN）",
                           "部分中间件/证书要求 FQDN，必要时改 /etc/hostname 和 /etc/hosts")
    return CheckResult("主机名", OK, f"{hostname} / {fqdn}")


def check_timezone() -> CheckResult:
    tz = os.environ.get("TZ") or ""
    if not tz and Path("/etc/timezone").exists():
        tz = Path("/etc/timezone").read_text(errors="ignore").strip()
    if not tz:
        try:
            from datetime import datetime
            tz = datetime.now().astimezone().tzname() or "未知"
        except Exception:
            tz = "未知"
    if "UTC" == tz.upper():
        return CheckResult("时区", WARN, "UTC", "国内客户环境通常用 Asia/Shanghai，日志对时会更方便")
    return CheckResult("时区", OK, tz)


# ---------------- 汇总 ----------------
def run_all(ports: list[int] | None = None, disk_path: str = "/") -> Report:
    report = Report()
    report.add(check_os())
    report.add(check_arch())
    report.add(check_memory())
    report.add(check_disk(disk_path))
    report.add(check_python())
    report.add(check_hostname())
    report.add(check_timezone())
    report.add(check_firewall())
    report.add(check_container())
    report.add(check_ports(ports or []))
    report.add(check_dns())
    report.add(check_writable())
    for result in check_tools():
        report.add(result)
    return report
