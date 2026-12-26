# Third-party notices

LMU LoadTelemetry is released under the [MIT License](LICENSE). It contains or ships with the work
of others listed here, which stays under its own licence.

## Code in this repository

**LMU Telemetry Lab**: the setup key table `SVM_MAPPING` in `lmu_gamerec.py`, from
<https://github.com/rabbit20031225/LMU-Telemetry-Lab> (`backend/app/services/setup_exporter.py`).

```text
MIT License

Copyright (c) 2026 LMU Telemetry Lab Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

**lmu-shift-beep**: the GT3 upshift rpm table `PUBLISHED` in `lmu_shift.py`, from
<https://github.com/MegaSzczur/lmu-shift-beep>. The values were measured by Blamant
(<https://www.youtube.com/watch?v=9aLDwIj8SJg>).

```text
MIT License

Copyright (c) 2026 LMU GT3 Optimal Shift Beep contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Bundled in the Windows installer

These are not part of the repository; the build adds them unmodified.

| Component | Licence |
|---|---|
| [Python](https://docs.python.org/3/license.html) and the libraries it comes with (Tcl/Tk, OpenSSL and others) | PSF License and the licences listed in Python's `LICENSE.txt`, installed as `licenses/python/LICENSE.txt` |
| [DuckDB](https://github.com/duckdb/duckdb-python) | MIT, licence text in the installed `duckdb` package metadata |
| [PyInstaller](https://pyinstaller.org/en/stable/license.html) bootloader | GPL 2.0 with an exception that allows bundling it with programs under any licence |

## File formats

MoTeC `.ld` and TinyPedal `.tplap` files are written by this project's own code, which includes no
code from MoTeC, TinyPedal or the projects that document those formats.
