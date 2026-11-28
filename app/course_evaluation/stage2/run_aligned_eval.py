from pathlib import Path
import sys

if __package__ in (None, ""):
    script_dir = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p).resolve() != script_dir]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.course_evaluation.stage2.common import WORK
from app.course_evaluation.stage2.run_retrieval import main

if __name__ == "__main__":
    if "--data" not in sys.argv:
        sys.argv.extend(["--data", str(WORK / "data/chunk_aligned_80")])
    main()
