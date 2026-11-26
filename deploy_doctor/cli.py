"""命令行入口：

    python -m deploy_doctor --ports 80,443,8080 --md report.md
"""
from __future__ import annotations

import argparse
import socket
import sys

from .checks import run_all
from .report import render_json, render_markdown, render_text


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="deploy_doctor",
        description="交付前环境自检：部署到客户机器之前，先确认环境不具备坑",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例：
  python -m deploy_doctor
  python -m deploy_doctor --ports 80,443,8080
  python -m deploy_doctor --ports 8080 --md report.md --json report.json
""",
    )
    parser.add_argument("--ports", default="", help="要检查是否被占用的端口，逗号分隔")
    parser.add_argument("--disk", default="/", help="检查哪个路径的磁盘空间，默认 /")
    parser.add_argument("--md", help="Markdown 报告输出路径")
    parser.add_argument("--json", help="JSON 结果输出路径")
    parser.add_argument("--quiet", action="store_true", help="只打印结论，不打印明细")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    ports = [int(p) for p in args.ports.replace("，", ",").split(",") if p.strip().isdigit()]

    report = run_all(ports=ports, disk_path=args.disk)
    machine = socket.gethostname()

    if args.quiet:
        print(f"通过 {report.ok_count}｜注意 {len(report.warns)}｜阻塞 {len(report.fails)}")
    else:
        print(render_text(report))

    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(render_markdown(report, machine=machine, ports=ports))
        print(f"\n✓ Markdown 报告：{args.md}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(render_json(report, machine=machine))
        print(f"✓ JSON 结果：{args.json}")

    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
