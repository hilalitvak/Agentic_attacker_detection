#!/usr/bin/env python3
"""
Dependency-free test runner (no pytest required). Discovers test_*.py modules in
this directory, runs every test_* function, and reports PASS / FAIL / SKIP with a
summary. Exit code is non-zero iff any test FAILED (skips do not fail the suite).

    python3 tests/run_tests.py          # from the part2 repo root
    OLLAMA_HOST=127.0.0.1:11434 python3 tests/run_tests.py   # also exercise judge

The same files are pytest-compatible: `pytest tests/` works if pytest is installed.
"""
import os, sys, importlib, traceback, types
import _bootstrap
from _bootstrap import SkipTest

HERE = os.path.dirname(os.path.abspath(__file__))


def discover():
    mods = []
    for fn in sorted(os.listdir(HERE)):
        if fn.startswith("test_") and fn.endswith(".py"):
            mods.append(importlib.import_module(fn[:-3]))
    return mods


def run():
    npass = nfail = nskip = 0
    failures = []
    for mod in discover():
        fns = [getattr(mod, n) for n in sorted(dir(mod))
               if n.startswith("test_") and isinstance(getattr(mod, n), types.FunctionType)]
        for fn in fns:
            name = f"{mod.__name__}.{fn.__name__}"
            try:
                fn()
            except SkipTest as e:
                nskip += 1
                print(f"SKIP {name}  ({e})")
            except Exception as e:
                nfail += 1
                failures.append((name, e, traceback.format_exc()))
                print(f"FAIL {name}  -> {type(e).__name__}: {e}")
            else:
                npass += 1
                print(f"PASS {name}")
    print("\n" + "=" * 60)
    print(f"  {npass} passed, {nfail} failed, {nskip} skipped")
    print("=" * 60)
    if failures:
        print("\nFAILURE DETAIL:")
        for name, _e, tb in failures:
            print(f"\n--- {name} ---\n{tb}")
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(run())
