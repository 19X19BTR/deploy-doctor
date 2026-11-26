"""报告输出：终端彩色摘要 + Markdown（可贴进交付邮件）。"""
from __future__ import annotations

import json
from datetime import datetime

from .checks import FAIL, OK, WARN, Report

STATUS_CN = {OK: "通过", WARN: "注意", FAIL: "阻塞"}


def render_text(report: Report) -> str:
    lines = ["环境自检结果", "=" * 46]
    for result in report.results:
        lines.append(f"  {result.emoji} {result.name:<10} {result.detail}")
        if result.status != OK and result.fix:
            lines.append(f"      → {result.fix}")
    lines.append("=" * 46)
    lines.append(f"通过 {report.ok_count} 项｜注意 {len(report.warns)} 项｜"
                 f"阻塞 {len(report.fails)} 项")
    if report.fails:
        lines.append("结论：不满足部署条件，先处理阻塞项")
    elif report.warns:
        lines.append("结论：可以部署，但注意上述告警项")
    else:
        lines.append("结论：环境检查全部通过，可以部署")
    return "\n".join(lines)


def render_markdown(report: Report, *, machine: str = "", ports: list[int] | None = None) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 交付前环境自检报告",
        "",
        f"- 生成时间：{now}",
        f"- 主机：{machine or '-'}",
        f"- 检查端口：{', '.join(map(str, ports)) if ports else '未指定'}",
        f"- 结论：**{'不满足部署条件' if report.fails else ('可部署，需注意告警' if report.warns else '全部通过')}**",
        "",
        "## 汇总",
        "",
        "| 通过 | 注意 | 阻塞 |",
        "| ---: | ---: | ---: |",
        f"| {report.ok_count} | {len(report.warns)} | {len(report.fails)} |",
        "",
        "## 明细",
        "",
        "| 状态 | 检查项 | 实测 | 处理建议 |",
        "| --- | --- | --- | --- |",
    ]
    for result in report.results:
        lines.append(f"| {result.emoji} {STATUS_CN.get(result.status, result.status)} | "
                     f"{result.name} | {result.detail} | {result.fix or '-'} |")
    if report.fails:
        lines += ["", "## 必须先解决的阻塞项", ""]
        for index, result in enumerate(report.fails, 1):
            lines.append(f"{index}. **{result.name}**：{result.detail}")
            if result.fix:
                lines.append(f"   - 处理：{result.fix}")
    lines += ["", "---", "", "_由 deploy-doctor 生成；工具只做只读检查，不修改目标机器_", ""]
    return "\n".join(lines)


def render_json(report: Report, *, machine: str = "") -> str:
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "machine": machine,
        "summary": {
            "ok": report.ok_count,
            "warn": len(report.warns),
            "fail": len(report.fails),
            "deployable": not report.fails,
        },
        "checks": [
            {"name": r.name, "status": r.status, "detail": r.detail,
             "fix": r.fix, "required": r.required}
            for r in report.results
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
