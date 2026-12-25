"""Write ``measured.csv`` from the three files of the data set (see README.md).

    python make_measured.py LGM50_cell02.csv LGM50_cell03.csv LGM50_cell04.csv

It keeps the discharges at C/2, 1C and 1.5C and the first half hour of rest after the one at 1C,
and in them one row in so many seconds and the last one. The values are those of the files.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

STEPS = {  # step of the test: rate, part, seconds between rows
    12: ("C/2", "discharge", 120.0),
    17: ("1C", "discharge", 60.0),
    18: ("1C", "rest", 60.0),
    22: ("1.5C", "discharge", 40.0),
}
REST = 1800.0  # s
COLUMNS = {
    "time [s]": "Step Time [s]",
    "current [A]": "Current [A]",
    "voltage [V]": "Voltage [V]",
    "cell [degC]": "Temperature Cell [degC]",
    "chamber [degC]": "Temperature Chamber [degC]",
}


def main(paths: list[str]) -> None:
    """Read the files named and write the table next to this script."""
    target = Path(__file__).with_name("measured.csv")
    with target.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["file", "rate", "part", *COLUMNS])
        for path in map(Path, paths):
            with path.open(encoding="latin-1", newline="") as source:
                lines = source.readlines()
            head = next(i for i, line in enumerate(lines) if line.startswith("Rec,"))
            rows = list(csv.DictReader(lines[head:]))
            for step, (rate, part, every) in STEPS.items():
                due = 0.0
                of_step = [r for r in rows if int(r["Step"]) == step]
                if part == "rest":
                    of_step = [r for r in of_step if float(r["Step Time [s]"]) <= REST]
                for row in of_step:
                    if float(row["Step Time [s]"]) >= due or row is of_step[-1]:
                        writer.writerow(
                            [path.stem, rate, part, *(row[name] for name in COLUMNS.values())]
                        )
                        due = float(row["Step Time [s]"]) + every - 1e-3


if __name__ == "__main__":
    main(sys.argv[1:])
