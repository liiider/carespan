"""M5.0 冻结的等待时限和字符上限。单位为秒、Unicode 字符。"""
from dataclasses import dataclass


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
