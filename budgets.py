"""M5.0 冻结的等待时限和字符上限。单位为秒、Unicode 字符。"""
import time
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps


@dataclass(frozen=True)
class Budget:
    seconds: int
    rounds: tuple
    prompt_chars: int


# 三轮分别计目录与定位、正文、关联补查。每次发送都另计包含历史与指令的总输入上限。
CONSULT = Budget(15, (2000, 3500, 1500), 12000)
READ = Budget(90, (5000, 9000, 6000), 24000)
DRAFT = Budget(75, (4000, 7000, 5000), 24000)
TASKS = {'consult': CONSULT, 'read': READ, 'draft': DRAFT}

# 以单次业务请求为界，工具选择、补读和生成共用同一个截止时刻。
_active = ContextVar('carespan_budget', default=None)


def timed(budget):
    def decorate(fn):
        @wraps(fn)
        def capped(*args, **kwargs):
            stop = time.monotonic() + budget.seconds
            parent = _active.get()
            if parent:
                stop = min(stop, parent[0])
            mark = _active.set((stop, budget))
            try:
                return fn(*args, **kwargs)
            finally:
                _active.reset(mark)
        return capped
    return decorate


def remaining(default, messages=None):
    from core import require
    current = _active.get()
    if not current:
        return default
    stop, budget = current
    left = stop - time.monotonic()
    require(left > 0, '请求已超时，请直接核对记录或改用人工处理。', 504)
    if messages:
        require(sum(len(m['content']) for m in messages) <= budget.prompt_chars,
                '本次输入超过限制，请缩小核对范围。', 413)
    return min(left, default)
