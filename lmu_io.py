"""Reading recordings (.csv.gz) that may be cut off.

A recording whose writer was killed (app closed during recording, PC shutdown, crash)
ends without the gzip end marker. gzip then raises EOFError at the very end and every
analysis of that file fails. The recorder flushes regularly, so everything up to the cut
is readable: open_csv() returns the rows up to the cut and drops the last, unfinished line.
"""

from __future__ import annotations

import gzip
import io
import sys
from pathlib import Path

_warned: set[str] = set()


class _TolerantGzip(gzip.GzipFile):
    truncated = False

    def _safe(self, fn, *a):
        try:
            return fn(*a)
        except EOFError:
            self.truncated = True
            return b""

    def read(self, size=-1):
        return self._safe(super().read, size)

    def read1(self, size=-1):
        return self._safe(super().read1, size)

    def peek(self, n=0):
        return self._safe(super().peek, n)


class _SafeText(io.TextIOWrapper):
    def __next__(self):
        line = super().__next__()
        if not line.endswith("\n") and getattr(self.buffer, "truncated", False):
            self._note()
            raise StopIteration
        return line

    def readline(self, size=-1):
        line = super().readline(size)
        if line and not line.endswith("\n") and getattr(self.buffer, "truncated", False):
            self._note()
            return ""
        return line

    def _note(self):
        name = getattr(self.buffer, "name", "")
        if name not in _warned:
            _warned.add(name)
            print(f"[WARN] {Path(str(name)).name}: recording was cut off (not closed); "
                  f"using the data up to the cut", file=sys.stderr)


def open_csv(path):
    """Text stream of a .csv.gz (tolerant of a cut-off end) or a plain .csv."""
    path = str(path)
    if path.endswith(".gz"):
        return _SafeText(_TolerantGzip(path, "rb"), encoding="utf-8", newline="")
    return open(path, "r", encoding="utf-8", newline="")
