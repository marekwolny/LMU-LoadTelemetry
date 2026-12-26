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
    """GzipFile, ktory przy ucietym koncu (EOFError) konczy czytanie na ostatniej pelnej linii.

    Niedokonczona linie odcinamy tutaj, na poziomie blokow bajtow (ogon po ostatnim
    '\n' czeka na nastepny blok), wiec tekst czyta szybki, natywny TextIOWrapper -
    bez kodu Pythona wywolywanego dla kazdej linii."""
    truncated = False
    _tail = b""
    _done = False

    def _chunk(self, fn, size):
        if self._done:
            return b""
        while True:
            try:
                data = fn(size)
            except EOFError:
                self.truncated = True
                self._done = True
                if self._tail:
                    _note(self.name)
                self._tail = b""
                return b""
            if not data:                      # normalny koniec pliku
                self._done = True
                out, self._tail = self._tail, b""
                return out
            data = self._tail + data
            cut = data.rfind(b"\n") + 1
            if cut:
                self._tail = data[cut:]
                return data[:cut]
            self._tail = data                 # jeszcze ani jednej pelnej linii - czytaj dalej

    def read(self, size=-1):
        if size is None or size < 0:
            parts = []
            while True:
                b = self._chunk(super().read1, 1 << 20)
                if not b:
                    return b"".join(parts)
                parts.append(b)
        return self._chunk(super().read, size)

    def read1(self, size=-1):
        return self._chunk(super().read1, size if size and size > 0 else 1 << 20)

    def readable(self):
        return True


def _note(name):
    name = str(name or "")
    if name not in _warned:
        _warned.add(name)
        print(f"[WARN] {Path(name).name}: recording was cut off (not closed); "
              f"using the data up to the cut", file=sys.stderr)


def dict_reader(fh):
    """Szybszy odpowiednik csv.DictReader (te same wyniki: puste wiersze pomijane,
    brakujace pola = None, nadmiarowe pod kluczem None)."""
    import csv
    rd = csv.reader(fh)
    try:
        hdr = next(rd)
    except StopIteration:
        return
    n = len(hdr)
    for row in rd:
        if len(row) == n:
            yield dict(zip(hdr, row))
        elif not row:
            continue
        elif len(row) < n:
            d = dict(zip(hdr, row))
            for k in hdr[len(row):]:
                d[k] = None
            yield d
        else:
            d = dict(zip(hdr, row))
            d[None] = row[n:]
            yield d


def open_csv(path):
    """Text stream of a .csv.gz (tolerant of a cut-off end) or a plain .csv."""
    path = str(path)
    if path.endswith(".gz"):
        return io.TextIOWrapper(_TolerantGzip(path, "rb"), encoding="utf-8", newline="")
    return open(path, "r", encoding="utf-8", newline="")
