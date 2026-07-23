"""
Ghi dữ liệu test ra file CSV.
"""

import csv
import logging
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Optional

from config.settings import settings, LoggerConfig

logger = logging.getLogger(__name__)


class CsvLogger:
    def __init__(self, config: LoggerConfig = None):
        self._config = config or settings.logger
        self._file = None
        self._writer: Optional[csv.DictWriter] = None
        self._fieldnames: Optional[list] = None
        self._rows_written = 0

    def start(self, fieldnames: list) -> Path:
        if self._file is not None:
            raise RuntimeError("Logger đã đang chạy, gọi stop() trước khi start() lại.")

        self._fieldnames = fieldnames
        timestamp_str = time.strftime("%Y%m%d_%H%M%S")
        filename = f"{self._config.filename_prefix}_{timestamp_str}.csv"
        filepath = self._config.data_dir / filename

        self._file = open(filepath, mode="w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._file, fieldnames=fieldnames)
        self._writer.writeheader()
        self._rows_written = 0

        logger.info("CsvLogger started, writing to %s", filepath)
        return filepath

    def write_row(self, row) -> None:
        if self._writer is None:
            raise RuntimeError("Logger chưa start(). Gọi start() trước.")

        row_dict = asdict(row) if is_dataclass(row) else dict(row)
        filtered_row = {k: row_dict.get(k) for k in self._fieldnames}
        self._writer.writerow(filtered_row)
        self._rows_written += 1

        if self._rows_written % self._config.flush_every_n_rows == 0:
            self._file.flush()

    def stop(self) -> None:
        if self._file is not None:
            self._file.flush()
            self._file.close()
            logger.info("CsvLogger stopped, %d rows written", self._rows_written)
        self._file = None
        self._writer = None
        self._fieldnames = None

    def is_running(self) -> bool:
        return self._file is not None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
