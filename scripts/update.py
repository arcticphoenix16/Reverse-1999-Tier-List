"""Run the whole pipeline: fetch data -> fetch art -> build site.

  python scripts/update.py              # full update
  python scripts/update.py --build-only # just rebuild after editing tiers.txt
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(script: str, *extra: str) -> None:
    print(f"\n== {script} ==", flush=True)
    code = subprocess.call([sys.executable, str(HERE / script), *extra])
    if code:
        sys.exit(code)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-only", action="store_true")
    args = ap.parse_args()
    if not args.build_only:
        run("fetch_data.py")
        run("fetch_art.py")
    run("build_site.py")
    run("mane.py", *([] if args.build_only else ["--fetch"]))
    run("rotations.py", *([] if args.build_only else ["--fetch"]))
