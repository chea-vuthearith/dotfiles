"""Gives each test file a throwaway environment of its own (../../beads/throwaway.sh)."""

import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
THROWAWAY = str(HERE.parents[1] / "beads/throwaway.sh")
MARK = "TEST_FILE_ISOLATED"
AT_ONCE = 3


def isolate():
    """Called by each test file before its other imports. Returns only in the process that runs this file alone; else it
    runs the same command there, once for each file when it names more than one."""
    if MARK in os.environ:
        return
    os.environ[MARK] = "1"
    command = [THROWAWAY, sys.executable, *sys.orig_argv[1:]]
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-p", "--pattern", default="test*.py")
    files = sorted(HERE.glob(parser.parse_known_args(sys.argv[1:])[0].pattern))
    if "discover" not in sys.argv or len(files) < 2:
        os.execv(THROWAWAY, command)

    def run(file):
        done = subprocess.run([*command, "-p", file.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = done.stdout.splitlines()
        print(done.stdout if done.returncode else f"{file.name}: {' '.join(line for line in lines[-3:] if line)}", flush=True)
        return done.returncode == 0

    with ThreadPoolExecutor(AT_ONCE) as pool:
        passed = list(pool.map(run, files))
    failed = [file.name for file, ok in zip(files, passed) if not ok]
    print(f"FAILED: {', '.join(failed)}" if failed else "OK", flush=True)
    os._exit(1 if failed else 0)  # unittest would take an exception for a failed import
