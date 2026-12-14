"""Start the dashboard on this machine only.

    python -m smartgrid.dashboard [--data-dir <folder>] [--port N] [--headless]

<folder> is where the demo data pack was unzipped, i.e. the folder that contains data/. The default is
SMARTGRID_ROOT, else the repository root. Reports and configs not found there are read from the repository.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from streamlit import logger as streamlit_logger

streamlit_logger.set_log_level("error")  # outside `streamlit run`, each cached loader in `data` warns on import

from smartgrid.dashboard import data  # noqa: E402

APP = Path(__file__).with_name("app.py")
ADDRESS = "127.0.0.1"


def missing_data(base: Path) -> list:
    """The demo-pack files the dashboard cannot do without that are not under `base`."""
    missing = []
    if not data.source_paths(base)["EM_VIRTUAL"].is_file():
        missing.append("data/processed/em_virtual.parquet")
    if not data.prediction_files(base):
        missing.append("data/predictions/runs/<run>/<model>_<val|test>.parquet")
    return missing


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m smartgrid.dashboard",
                                     description=f"Start the read-only dashboard on {ADDRESS}.")
    parser.add_argument("--data-dir", type=Path,
                        help="folder that contains data/ (where the demo data pack was unzipped); "
                             "default: SMARTGRID_ROOT, else the repository root")
    parser.add_argument("--port", type=int, help="default: Streamlit's (8501, or the next free port)")
    parser.add_argument("--headless", action="store_true", help="do not open a browser")
    args = parser.parse_args(argv)

    base = (args.data_dir or data.root()).expanduser().resolve()
    missing = missing_data(base)
    if missing:
        print(f"Demo data not found in {base}", *(f"  missing: {name}" for name in missing),
              'Download smartgrid-demo-data.zip and unzip it there: see "Run the dashboard" in README.md.',
              sep="\n", file=sys.stderr)
        return 1

    command = [sys.executable, "-m", "streamlit", "run", str(APP),
               "--server.address", ADDRESS,
               "--server.headless", "true" if args.headless else "false",
               "--server.showEmailPrompt", "false",
               "--browser.gatherUsageStats", "false"]
    if args.port:
        command += ["--server.port", str(args.port)]
    try:
        return subprocess.call(command, env={**os.environ, "SMARTGRID_ROOT": str(base)})
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
