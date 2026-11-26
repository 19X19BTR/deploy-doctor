#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deploy-doctor 的单元测试（标准库 unittest，不依赖网络）。"""
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from deploy_doctor import checks  # noqa: E402
from deploy_doctor.checks import FAIL, OK, WARN, CheckResult, Report  # noqa: E402


class TestHelpers(unittest.TestCase):
    def test_human_bytes(self):
        self.assertEqual(checks.human_bytes(512), "512 B")
        self.assertEqual(checks.human_bytes(1024), "1.0 KB")
        self.assertEqual(checks.human_bytes(1024 ** 3 * 14.4), "14.4 GB")

    def test_parse_os_release(self):
        text = 'NAME="Ubuntu"\nVERSION="22.04 LTS (Jammy)"\nID=ubuntu\n# comment\n'
        info = checks.parse_os_release(text)
        self.assertEqual(info["NAME"], "Ubuntu")
        self.assertEqual(info["VERSION"], "22.04 LTS (Jammy)")
        self.assertEqual(info["ID"], "ubuntu")

    def test_parse_os_release_空输入(self):
        self.assertEqual(checks.parse_os_release(""), {})

    def test_parse_meminfo(self):
        text = "MemTotal:       16384000 kB\nMemFree:         8192000 kB\nBuffers:          1000 kB\n"
        values = checks.parse_meminfo(text)
        self.assertEqual(values["MemTotal"], 16384000)
        self.assertEqual(values["MemFree"], 8192000)

    def test_version_tuple(self):
        self.assertEqual(checks.version_tuple("22.04"), (22, 4))
        self.assertEqual(checks.version_tuple("5.15.0-91-generic"), (5, 15, 0, 91))
        self.assertEqual(checks.version_tuple("abc"), ())


class TestReport(unittest.TestCase):
    def test_统计与退出码(self):
        report = Report()
        report.add(CheckResult("a", OK, "好"))
        report.add(CheckResult("b", WARN, "注意"))
        self.assertEqual(report.ok_count, 1)
        self.assertEqual(len(report.warns), 1)
        self.assertEqual(report.exit_code, 0)   # 只有 warn 不算失败

        report.add(CheckResult("c", FAIL, "坏了"))
        self.assertEqual(len(report.fails), 1)
        self.assertEqual(report.exit_code, 1)

    def test_emoji(self):
        self.assertEqual(CheckResult("a", OK, "").emoji, "✓")
        self.assertEqual(CheckResult("a", WARN, "").emoji, "!")
        self.assertEqual(CheckResult("a", FAIL, "").emoji, "✗")


class TestChecks(unittest.TestCase):
    def test_内存不足判阻塞(self):
        fake = "MemTotal:        1048576 kB\n"   # 1 GB
        with mock.patch.object(Path, "exists", return_value=True), \
             mock.patch.object(Path, "read_text", return_value=fake):
            result = checks.check_memory(min_gb=2.0)
        self.assertEqual(result.status, FAIL)
        self.assertIn("1.0 GB", result.detail)

    def test_内存充足判通过(self):
        fake = "MemTotal:       33554432 kB\n"   # 32 GB
        with mock.patch.object(Path, "exists", return_value=True), \
             mock.patch.object(Path, "read_text", return_value=fake):
            result = checks.check_memory(min_gb=2.0)
        self.assertEqual(result.status, OK)

    def test_磁盘不存在目录记warn(self):
        result = checks.check_disk("/绝对不存在的路径/xyz")
        self.assertEqual(result.status, WARN)

    def test_Python版本过低判阻塞(self):
        result = checks.check_python(min_version=(99, 0))
        self.assertEqual(result.status, FAIL)

    def test_Python版本正常(self):
        self.assertEqual(checks.check_python((3, 6)).status, OK)

    def test_端口被占用能报出来(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("0.0.0.0", 0))
        sock.listen(1)
        busy_port = sock.getsockname()[1]
        try:
            result = checks.check_ports([busy_port])
        finally:
            sock.close()
        self.assertEqual(result.status, FAIL)
        self.assertIn(str(busy_port), result.detail)

    def test_未指定端口直接通过(self):
        self.assertEqual(checks.check_ports([]).status, OK)

    def test_目录可写(self):
        self.assertEqual(checks.check_writable("/tmp").status, OK)

    def test_目录不可写判阻塞(self):
        result = checks.check_writable("/proc")
        self.assertEqual(result.status, FAIL)

    def test_缺少必需工具判阻塞(self):
        with mock.patch("shutil.which", return_value=None):
            results = checks.check_tools(required=["definitely-not-a-real-tool"])
        self.assertEqual(results[0].status, FAIL)
        self.assertIn("definitely-not-a-real-tool", results[0].detail)

    def test_必需工具齐全(self):
        with mock.patch("shutil.which", return_value="/usr/bin/x"):
            results = checks.check_tools(required=["git"])
        self.assertEqual(results[0].status, OK)

    def test_防火墙未检测到判通过(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(checks.check_firewall().status, OK)

    def test_SELinux_enforcing判注意(self):
        def fake_which(tool):
            return "/usr/sbin/getenforce" if tool == "getenforce" else None

        completed = mock.Mock()
        completed.stdout = "Enforcing\n"
        with mock.patch("shutil.which", side_effect=fake_which), \
             mock.patch("subprocess.run", return_value=completed):
            result = checks.check_firewall()
        self.assertEqual(result.status, WARN)
        self.assertIn("SELinux", result.detail)

    def test_DNS_非法域名判阻塞(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror("no")):
            result = checks.check_dns("invalid.invalid")
        self.assertEqual(result.status, FAIL)

    def test_容器环境无docker也算通过(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(checks.check_container().status, OK)

    def test_时区UTC判注意(self):
        with mock.patch.dict("os.environ", {"TZ": "UTC"}, clear=False), \
             mock.patch.object(Path, "exists", return_value=False):
            self.assertEqual(checks.check_timezone().status, WARN)


class TestRunAll(unittest.TestCase):
    def test_汇总包含关键检查项(self):
        report = checks.run_all(ports=[47001], disk_path="/tmp")
        names = [r.name for r in report.results]
        for expected in ("操作系统", "CPU 架构", "内存", "磁盘空间", "Python 版本",
                         "端口占用", "DNS 解析", "目录可写", "必需工具"):
            self.assertIn(expected, names)
        self.assertGreaterEqual(len(names), 13)


if __name__ == "__main__":
    unittest.main()
