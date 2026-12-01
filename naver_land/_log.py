"""naver-land-monitor 에서 옮겨 온 모듈용 로거 어댑터.

원본 모듈은 loguru 의 `logger.info("{} 건", n)` 처럼 중괄호 형식을 쓴다.
loguru 를 새로 설치하지 않고 표준 logging 으로 같은 호출을 받기 위해 만든다.
"""
from __future__ import annotations

import logging
from typing import Any


class _BraceLogger:
    """`logger.info("{} {}", a, b)` 를 표준 logging 으로 넘긴다. 형식이 깨져도 예외를 던지지 않는다."""

    def __init__(self, name: str) -> None:
        self._logger = logging.getLogger(name)

    def _emit(self, level: int, message: Any, *args: Any) -> None:
        text = str(message)
        if args:
            try:
                text = text.format(*args)
            except (IndexError, KeyError, ValueError):
                text = f"{text} {args}"
        self._logger.log(level, text)

    def debug(self, message: Any, *args: Any) -> None:
        self._emit(logging.DEBUG, message, *args)

    def info(self, message: Any, *args: Any) -> None:
        self._emit(logging.INFO, message, *args)

    def warning(self, message: Any, *args: Any) -> None:
        self._emit(logging.WARNING, message, *args)

    def error(self, message: Any, *args: Any) -> None:
        self._emit(logging.ERROR, message, *args)


logger = _BraceLogger("naver_land.ported")
