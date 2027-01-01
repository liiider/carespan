"""可选的单任务 Agent 接口。加载本模块不启动 Node 或模型。"""
from functools import partial
from pathlib import Path

from .runtime import Adapter, Limits, RecoverableToolError, Result, RunError, Tool, run as _run

_root = Path(__file__).resolve().parent
PI = Adapter('pi', ('node', '--permission', f'--allow-fs-read={_root / "node_modules"}',
                    f'--allow-fs-read={_root / "pi.mjs"}', str(_root / 'pi.mjs')),
             '请检查 Node 版本并执行 npm ci --prefix agent_core --ignore-scripts')
run = partial(_run, adapter=PI)

__all__ = ['PI', 'Adapter', 'Limits', 'RecoverableToolError', 'Result', 'RunError', 'Tool', 'run']
