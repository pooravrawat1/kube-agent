"""The file and CSV operations exposed to the agent."""

import csv
import io
import math
import os
import stat
from pathlib import Path
from uuid import uuid4


RESULT_NAME = "result.json"
TEXT_LIMIT = 8 * 1024
CSV_LIMIT = 64 * 1024
MAX_COLUMNS = 16


class ToolError(ValueError):
    """An invalid tool request or input file."""


class Workspace:
    def __init__(self, directory: Path):
        self.directory = directory

    def __enter__(self):
        self.fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        return self

    def __exit__(self, exc_type, exc, traceback):
        os.close(self.fd)

    @staticmethod
    def _file_name(path):
        if (not path or path.startswith(".") or "/" in path or "\\" in path
                or any(ord(character) < 32 for character in path)
                or path == RESULT_NAME):
            raise ToolError("path must be a visible file name within the workspace")
        return path

    @staticmethod
    def _regular_file(info):
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1

    def list_files(self):
        files = []
        for name in sorted(os.listdir(self.fd)):
            if name.startswith(".") or name == RESULT_NAME:
                continue
            try:
                self._file_name(name)
                info = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            except (FileNotFoundError, ToolError):
                continue
            if self._regular_file(info):
                files.append(name)
        return {"files": files[:100], "truncated": len(files) > 100}

    def _read(self, path, limit):
        name = self._file_name(path)
        # Open relative to the already open directory. Never follow the final link.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(name, flags, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as file:
            if not self._regular_file(os.fstat(file.fileno())):
                raise ToolError("path must refer to a regular file with no other links")
            data = file.read(limit + 1)
        if len(data) > limit:
            raise ToolError(f"file exceeds the {limit}-byte limit")
        return data.decode("utf-8")

    def read_text(self, path):
        return {"content": self._read(path, TEXT_LIMIT)}

    def write_text(self, path, content):
        name = self._file_name(path)
        data = content.encode("utf-8")
        if len(data) > TEXT_LIMIT:
            raise ToolError(f"content exceeds the {TEXT_LIMIT}-byte limit")
        self._replace_file(name, data)
        return {"path": name, "bytes_written": len(data)}

    def write_result(self, text):
        self._replace_file(RESULT_NAME, text.encode("utf-8"))

    def _replace_file(self, name, data):
        try:
            existing = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not self._regular_file(existing):
                raise ToolError("output must be a regular file with no other links")

        temporary = f".write-{uuid4().hex}"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self.fd)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(data)
            # Rename replaces the directory entry itself even if it became a link.
            os.replace(temporary, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=self.fd)
            except FileNotFoundError:
                pass
            raise

    def analyze_csv(self, path):
        return csv_statistics(self._read(path, CSV_LIMIT))


def csv_statistics(text):
    """Summarize finite numeric columns, ignoring their blank cells."""
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    header = [name.strip() for name in next(reader, [])]
    if not header or "" in header or len(header) != len(set(header)):
        raise ToolError("CSV needs unique, nonempty column names")
    if len(header) > MAX_COLUMNS or any(len(name) > 80 for name in header):
        raise ToolError("CSV column count or name length exceeds the limit")

    columns = [[] for _ in header]
    row_count = 0
    for row in reader:
        if not row:
            continue
        if len(row) != len(header):
            raise ToolError(f"CSV line {reader.line_num} has the wrong number of fields")
        row_count += 1
        for values, raw in zip(columns, row):
            if raw.strip():
                values.append(raw)

    stats = {}
    for name, raw_values in zip(header, columns):
        if not raw_values:
            continue
        try:
            values = [float(value) for value in raw_values]
        except ValueError:
            continue
        if not all(math.isfinite(value) for value in values):
            raise ToolError(f"CSV column {name!r} contains a nonfinite number")
        try:
            total = math.fsum(values)
        except OverflowError as error:
            raise ToolError(f"CSV column {name!r} exceeds the numeric range") from error
        stats[name] = {
            "count": len(values),
            "sum": total,
            "mean": total / len(values),
            "min": min(values),
            "max": max(values),
        }
    if not stats:
        raise ToolError("CSV has no numeric columns with observations")
    return {"row_count": row_count, "numeric_columns": stats}
