"""Command line for a frozen morning or evening issue."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path

from . import continuity, gateway
from .pipeline import Incomplete, produce
from .records import read


def history(path):
    return continuity.history([path])[0] if path else []


def cache_only(**kwargs):
    # Do not silently fall back to a different issue during an offline replay.
    raise Incomplete('no saved response for ' + kwargs['model'])


def main():
    parser = argparse.ArgumentParser(description='编排 HotDay 早晚刊，默认只执行离线初选')
    parser.add_argument('--input', type=Path, required=True, help='采集完成的 JSONL')
    parser.add_argument('--output', type=Path, required=True, help='每期单独的工作目录')
    parser.add_argument('--cutoff', type=datetime.fromisoformat, required=True, help='带时区的截稿时间')
    parser.add_argument('--slot', choices=['morning', 'evening'], required=True)
    parser.add_argument('--number', required=True)
    prior = parser.add_mutually_exclusive_group()
    prior.add_argument('--archive', type=Path, help='从刊期根目录自动取最近三份已验收定稿')
    prior.add_argument('--previous', type=Path, action='append', default=[],
                        help='可重复传入近几期 issue.json，旧 URL 数组只做链接去重')
    parser.add_argument('--edit', type=Path, help='人工选题、校样与插图清单')
    parser.add_argument('--newsroom', action='store_true',
                        help='启用早晚刊分工、全量资料回查和选题故障回退，默认 180 选 32，候补 12')
    parser.add_argument('--magazine', action='store_true',
                        help='启用新版选题、时间核对、文风审读和独立末篇，包含 --newsroom')
    parser.add_argument('--count', type=int)
    parser.add_argument('--reserves', type=int)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=3)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--live', action='store_true', help='允许请求模型，可能计费')
    mode.add_argument('--replay', action='store_true', help='只读取本期缓存，缺失即停')
    parser.add_argument('--rules-only', action='store_true', help='不请求选题模型，仍可写稿')
    parser.add_argument('--illustrate', action='store_true', help='向图像模型请求封面和至多两张内页插图')
    stage = parser.add_mutually_exclusive_group()
    stage.add_argument('--select-only', action='store_true', help='只选题，保留与规则初选的对照')
    stage.add_argument('--draft-only', action='store_true', help='输出草稿后停止')
    args = parser.parse_args()
    try:
        with args.input.open(encoding='utf-8') as stream:
            rows = [json.loads(line) for line in stream if line.strip()]
        client = gateway.call if args.live else cache_only if args.replay else None
        illustrator = (cache_only if args.replay else gateway.illustrate) if args.illustrate else None
        paths = (continuity.published(args.archive, args.number, args.cutoff.date())
                 if args.archive else args.previous)
        previous, recent = continuity.history(paths)
        desk = args.newsroom or args.magazine
        count, reserves, limit = (32, 12, 180) if desk else (30, 10, 120)
        options = {}
        if desk:
            if args.magazine:
                options['magazine'] = True
            options.update(full_window=True, reviewer=os.getenv('PRESS_REVIEWER', 'gpt-6.2-sol'),
                           ranker=os.getenv('PRESS_RANKER') or None,
                           routine=os.getenv('PRESS_ROUTINE', 'gpt-6-luna'),
                           fallback=os.getenv('PRESS_CHOOSER_FALLBACK', 'gpt-6-luna'))
        result = produce(rows, args.output, illustrator=illustrator, image_model=os.getenv('PRESS_IMAGE_MODEL'),
                         cutoff=args.cutoff, slot=args.slot, number=args.number,
                         previous=previous, recent=recent, edit=read(args.edit) if args.edit else {},
                         count=count if args.count is None else args.count,
                         reserves=reserves if args.reserves is None else args.reserves,
                         limit=limit if args.limit is None else args.limit, workers=args.workers,
                         client=client, recommend=not args.rules_only, select_only=args.select_only,
                         draft_only=args.draft_only,
                         chooser=os.getenv('PRESS_CHOOSER', 'models/gemini-3.8-flash' if desk else 'gpt-6-luna'),
                         writer=os.getenv('PRESS_WRITER', 'gpt-6.2-sol'),
                         brief=os.getenv('PRESS_BRIEF', 'gpt-6-luna'), **options)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        parser.exit(1, f'出版未完成，{exc}\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
