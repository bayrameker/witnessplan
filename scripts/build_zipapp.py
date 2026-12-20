# SPDX-License-Identifier: AGPL-3.0-only
"""Build a portable CLI from the same package as the wheel."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "witnessplan"


def build(target):
    # Stable paths and timestamps make independent builds easy to compare.
    files = [ROOT / "LICENSE", PACKAGE / "review.html", *sorted(PACKAGE.glob("*.py"))]
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            ZipInfo("__main__.py"),
            "from witnessplan.cli import main\nraise SystemExit(main())\n",
        )
        for path in files:
            archive.writestr(
                ZipInfo(path.relative_to(ROOT).as_posix()),
                path.read_bytes(),
                compress_type=ZIP_DEFLATED,
            )


if __name__ == "__main__":
    output = ROOT / "dist" / "witnessplan.pyz"
    output.parent.mkdir(exist_ok=True)
    build(output)
    print(output.name)
