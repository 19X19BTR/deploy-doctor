#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报告渲染的单元测试。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from deploy_doctor.checks import FAIL, OK, WARN, CheckResult, Report  # noqa: E402
from deploy_doctor.report import render_json, render_markdown, render_text  # noqa: E402


def sample_report() -> Report:
    report = Report()
    report.add(CheckResult("操作系统", OK, "Ubuntu 22.04 LTS"))
    report.add(CheckResult("端口占用", FAIL, "8080 已被占用", "换端口或停掉旧服务"))
    report.add(CheckResult("可选工具", WARN, "缺少：ss", "排障时可能用到"))
    return report


class TestRenderText(unittest.TestCase):
    def test_含汇总与结论(self):
        text = render_text(sample_report())
        self.assertIn("通过 1 项", text)
        self.assertIn("阻塞 1 项", text)
        self.assertIn("不满足部署条件", text)

    def test_修复建议会出现(self):
        self.assertIn("换端口或停掉旧服务", render_text(sample_report()))

    def test_全通过时的结论(self):
        report = Report()
        report.add(CheckResult("a", OK, "好"))
        self.assertIn("全部通过", render_text(report))


class TestRenderMarkdown(unittest.TestCase):
    def test_结构(self):
        md = render_markdown(sample_report(), machine="web-01", ports=[8080])
        self.assertIn("# 交付前环境自检报告", md)
        self.assertIn("| 状态 | 检查项 | 实测 | 处理建议 |", md)
        self.assertIn("web-01", md)
        self.assertIn("8080", md)

    def test_阻塞项单列一节(self):
        md = render_markdown(sample_report())
        self.assertIn("## 必须先解决的阻塞项", md)
        self.assertIn("端口占用", md)

    def test_没有阻塞项时不出现该节(self):
        report = Report()
        report.add(CheckResult("a", OK, "好"))
        md = render_markdown(report)
        self.assertNotIn("必须先解决的阻塞项", md)
        self.assertIn("全部通过", md)


class TestRenderJson(unittest.TestCase):
    def test_可解析且字段齐全(self):
        payload = json.loads(render_json(sample_report(), machine="web-01"))
        self.assertEqual(payload["machine"], "web-01")
        self.assertFalse(payload["summary"]["deployable"])
        self.assertEqual(payload["summary"]["fail"], 1)
        self.assertTrue(any(c["name"] == "端口占用" for c in payload["checks"]))


if __name__ == "__main__":
    unittest.main()
