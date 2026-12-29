"""Exit code 0: safe to ship. 1: it got worse. 2: the test itself could not run."""
import argparse
import sys
from pathlib import Path

from . import report
from .models import Recorder
from .runner import compare, load, run


def main() -> int:
    parser = argparse.ArgumentParser(prog="regression-gate", description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--live", action="store_true",
                        help="call the models for replies that are not recorded yet (may cost money)")
    parser.add_argument("--out", type=Path, default=Path("reports"), help="folder for history and the HTML report")
    args = parser.parse_args()
    try:
        config = load(args.config)
        recorder = Recorder(config.recordings, args.live)
        finished = False
        try:
            before, after = (run(config, version, recorder) for version in (config.baseline, config.candidate))
            finished = True
        finally:
            if args.live:
                recorder.save(finished)
        summary = compare(config, before, after)
        history = report.save(args.out / "history.db", config.baseline.model, config.candidate.model, summary)
        (args.out / "report.html").write_text(report.html(summary, history), encoding="utf-8")
    except Exception as error:  # a gate that cannot run must never look like a pass
        print(f"could not run: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(report.text(summary))
    return 1 if summary["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
