"""python3 -B -m agent_core 默认使用虚构资料和预设模型响应。"""
import argparse
import asyncio

from core import Fault

from . import PI, RunError, run
from .lab import DOCS, QUESTION, SYSTEM, replay, sources
from .private import private_chat


def progress(event):
    if event['type'] == 'model':
        print(f"第 {event['round']} 轮请求", flush=True)
    else:
        ref = event['args'].get('ref', '')
        print(f"  调用只读工具 {event['name']} {ref}".rstrip(), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='显式指定私有模型 JSON 配置，使用真实模型')
    parser.add_argument('--task', help='使用私有模型时替换默认问题，限虚构资料')
    args = parser.parse_args()
    if args.task is not None and not args.config:
        parser.error('离线回放使用固定任务，自定义问题需指定 --config')
    question = args.task or QUESTION
    print('内核', PI.name, '·', '私有模型' if args.config else '离线回放（模拟模型，不联网）')
    print(question)
    chat = private_chat(args.config) if args.config else replay
    result = asyncio.run(run(question, system=SYSTEM, tools=sources(DOCS), chat=chat, emit=progress))
    print(result.text)
    print(f'模型请求 {result.rounds} 次，工具执行 {result.calls} 次，耗时 {result.elapsed_ms} 毫秒，'
          f'Token 合计 {result.tokens or "未提供"}')


if __name__ == '__main__':
    try:
        main()
    except (RunError, Fault) as exc:
        raise SystemExit(str(exc)) from exc
    except KeyboardInterrupt:
        raise SystemExit('已取消')
