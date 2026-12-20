# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Legacy script entry point. The package also supports python -m witnessplan."""

from witnessplan.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
