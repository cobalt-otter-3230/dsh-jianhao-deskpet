"""建豪桌宠启动入口。

直接运行：
    python main.py

双击「启动桌宠.bat」即可无控制台窗口地运行。
"""

from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path


def _write_crash_log(text: str) -> None:
    try:
        log_path = Path(__file__).resolve().parent / "deskpet_error.log"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + text + "\n")
    except Exception:
        pass


if __name__ == "__main__":
    # 无控制台的 pythonw 运行时没有 stderr，记录到日志方便排查。
    try:
        from deskpet.app import main as run_pet

        raise SystemExit(run_pet(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception:
        details = traceback.format_exc()
        _write_crash_log(details)
        if sys.stderr is not None:
            sys.stderr.write(details)
        raise
