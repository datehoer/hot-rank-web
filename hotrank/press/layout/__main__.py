"""Run with python -m hotrank.press.layout --issue issue.json --output edition.pdf."""

import argparse
import json
from pathlib import Path

from . import render


def main():
    parser = argparse.ArgumentParser(description="离线排印并验收 HotDay PDF")
    parser.add_argument("--issue", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = render(args.issue, args.output)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"排印失败：{error}\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
