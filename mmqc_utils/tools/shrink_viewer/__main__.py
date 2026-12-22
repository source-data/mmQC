import sys
from pathlib import Path

if __package__ in (None, ""):  # run as `python tools/shrink_viewer`: make the package importable
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shrink_viewer.cli import main  # noqa: E402

sys.exit(main())
