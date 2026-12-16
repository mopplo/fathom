"""Alias for fathom-exec --mode paper --strategies cex_ma (one-release compat)."""

from __future__ import annotations

import sys

from fathom.jobs.exec_job import main as exec_main


def run() -> int:
    # exec_job.main calls sys.exit; wrap for library use
    try:
        exec_main(["--mode", "paper", "--strategies", "cex_ma"])
    except SystemExit as e:
        return int(e.code or 0)
    return 0


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
