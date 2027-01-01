"""由宿主提供模型和本次获准的只读工具。下一步做什么完全交给适配器。"""
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping, Optional, Tuple

MAX_FRAME = 2 << 20


class RunError(Exception):
    pass


class ToolBlocked(RunError):
    """授权、预算或协议失败时丢弃整轮暂存。"""


class RecoverableToolError(Exception):
    """仅限宿主明确允许纠正的输入错误。"""


@dataclass(frozen=True)
class Adapter:
    name: str
    command: Tuple[str, ...]
    setup: str = '请检查内核运行环境'


@dataclass(frozen=True)
class Tool:
    description: str
    parameters: dict
    read: Callable[[dict], Awaitable[dict]]


@dataclass(frozen=True)
class Limits:
    seconds: float = 90
    rounds: int = 8
    calls: int = 12
    input_chars: int = 24000
    result_chars: int = 9000


@dataclass(frozen=True)
class Result:
    text: str
    rounds: int
    calls: int
    elapsed_ms: int
    tokens: Optional[int]


async def _send(proc, data):
    line = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    if len(line) > MAX_FRAME:
        raise RunError('本轮消息过大')
    proc.stdin.write(line + b'\n')
    await proc.stdin.drain()


async def _receive(proc, adapter):
    try:
        line = await proc.stdout.readline()
        if not line:
            raise RunError(f'{adapter.name} 已退出，{adapter.setup}')
        packet = json.loads(line)
        if not isinstance(packet, dict) or not isinstance(packet.get('type'), str):
            raise ValueError
        return packet
    except ValueError as exc:
        raise RunError('内核消息格式异常或过大') from exc


async def run(prompt: str, *, system: str, tools: Mapping[str, Tool],
              chat: Callable[[list, list], Awaitable[str]], adapter: Adapter,
              limits=Limits(), emit=lambda event: None) -> Result:
    """每次运行一个独立会话。取消 asyncio Task 会终止子进程。chat 返回一轮 SSE 文本。"""
    if not prompt.strip() or len(prompt) + len(system) > limits.input_chars:
        raise RunError('请提供有效任务并控制输入长度')
    started = time.monotonic()
    allowed = dict(tools)
    definitions = [dict(name=name, description=t.description, parameters=t.parameters)
                   for name, t in allowed.items()]

    async def exchange(proc):
        await _send(proc, dict(type='start', system=system, prompt=prompt, tools=definitions))
        rounds = calls = corrections = 0
        previous = None
        while True:
            packet = await _receive(proc, adapter)
            kind = packet['type']
            if kind == 'model':
                rounds += 1
                if rounds > limits.rounds:
                    raise ToolBlocked('已达模型调用上限')
                messages = packet.get('messages')
                if not isinstance(messages, list) or not messages:
                    raise RunError('模型输入格式异常')
                if len(json.dumps([messages, definitions], ensure_ascii=False)) > limits.input_chars:
                    raise ToolBlocked('本轮输入过长，请缩小查阅范围')
                emit(dict(type='model', round=rounds))
                body = await chat(messages, definitions)
                await _send(proc, dict(body=body))
            elif kind == 'tool':
                name, args = packet.get('name'), packet.get('args')
                if not isinstance(name, str) or name not in allowed or not isinstance(args, dict):
                    raise ToolBlocked('工具未授权或参数格式错误')
                calls += 1
                if calls > limits.calls:
                    raise ToolBlocked('已达工具调用上限')
                progress = {'list':'正在查看资料目录', 'read':'正在查阅原文', 'grep':'正在检索资料',
                            'query':'正在核对统计和安排', 'emit_artifact':'正在校验成果引用'}
                emit(dict(type='tool', name=name, call=calls, args=dict(args),
                          progress=f"{progress.get(name, name)} {args.get('ref', '')}".strip()))
                # 每次重新交给宿主核实引用和范围，不接受适配器指定的身份或执行路径。
                recoverable = False
                try:
                    value = await allowed[name].read(args)
                except RecoverableToolError as exc:
                    recoverable = True
                    corrections += 1
                    if corrections > 2:
                        raise ToolBlocked('已达工具纠错上限') from exc
                    value = dict(error=dict(recoverable=True, message=str(exc), remaining=2-corrections))
                    emit(dict(type='correction', name=name, **value))
                text = json.dumps(value, ensure_ascii=False, allow_nan=False)
                if len(text) > limits.result_chars:
                    raise ToolBlocked('工具结果过长，未送入模型')
                if previous == (name, args, text):
                    raise ToolBlocked('连续重复相同查询且没有新资料')
                previous = name, args, text
                await _send(proc, dict(text=text, recoverable=recoverable))
            elif kind == 'done':
                text = packet.get('text')
                if isinstance(text, str):
                    text = re.sub(r'<think>.*?(?:</think>|$)', '', text, flags=re.S | re.I).strip()
                if not rounds or not isinstance(text, str) or not text.strip():
                    raise RunError('内核没有返回有效结果')
                tokens = packet.get('tokens')
                if type(tokens) is not int or tokens <= 0:
                    tokens = None
                elapsed = round(1000 * (time.monotonic() - started))
                emit(dict(type='stats', rounds=rounds, calls=calls, elapsed_ms=elapsed, tokens=tokens))
                return Result(text, rounds, calls, elapsed, tokens)
            elif kind == 'invalid_tool':
                raise ToolBlocked('内核拒绝了未注册的工具或无效参数')
            else:
                raise RunError('内核执行失败，未采用未完成的结果')

    try:
        proc = await asyncio.create_subprocess_exec(
            *adapter.command, env={'PATH': os.environ.get('PATH', os.defpath)}, limit=MAX_FRAME,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
    except OSError as exc:
        raise RunError(f'无法启动 {adapter.name}，{adapter.setup}') from exc
    try:
        return await asyncio.wait_for(exchange(proc), limits.seconds)
    except asyncio.TimeoutError as exc:
        raise RunError('任务超时，已停止执行') from exc
    except (BrokenPipeError, ConnectionResetError) as exc:
        raise RunError('内核连接已中断') from exc
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.communicate()
