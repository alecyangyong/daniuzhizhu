"""daniuzhizhu 架构闸门：把历史踩坑做成可执行断言。

设计原则（抄 zlib 的 internal/guard + Scrapling 的汇总闸门）：
  1. 判据只有一份实现，下沉到 rules.py；脚本只 import，不许另写一份。
  2. 每条规则必须配「反向自测」——把当年的错误代码喂进去，必须变红。
  3. 闸门报错直接写修法，不只说 forbidden。
  4. 汇总闸门跑完所有检查再统一判定，不因第一个失败就中断（盲区看不见）。
"""
from .checker import run_all, Finding

__all__ = ["run_all", "Finding"]
__version__ = "2.2.2"
