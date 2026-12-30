"""Runs the same tests as `python -m unittest`, four test files at a time."""

import io
import sys
import unittest
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import cache
from multiprocessing import active_children, get_context

# More at once saves little, because the longest file alone takes most of the time.
FILES_AT_ONCE = 4
START_LIMIT_SECONDS = 60


def set_up(barrier):
    global all_processes
    all_processes = barrier


@cache
def load_files():
    # The files with the most tests go first, so a long one doesn't start last.
    return sorted(unittest.defaultTestLoader.discover("."), key=lambda file: file.countTestCases(), reverse=True)


def list_files():
    # Waiting for the others makes each process load the tests itself.
    all_processes.wait()
    return [(str(file), file.countTestCases()) for file in load_files()]


def run_file(number):
    output = io.StringIO()
    # `python -m unittest` treats warnings the same way.
    warnings = None if sys.warnoptions else "default"
    result = unittest.TextTestRunner(output, warnings=warnings).run(load_files()[number])
    return result.wasSuccessful(), bool(result.skipped or result.expectedFailures), output.getvalue()


def main():
    context = get_context("spawn")
    # Without a time limit, the others would wait forever for a process that never started.
    barrier = context.Barrier(FILES_AT_ONCE, timeout=START_LIMIT_SECONDS)
    with ProcessPoolExecutor(FILES_AT_ONCE, context, set_up, (barrier,)) as pool:
        lists = [pool.submit(list_files) for _ in range(FILES_AT_ONCE)]
        # This leaves out a process that has already ended, so it comes before the tests.
        processes = active_children()
        files, *others = [each.result() for each in lists]
        for other in others:
            if other != files:
                raise RuntimeError(f"two processes loaded different tests: {set(files) ^ set(other)}")
        test_count = sum(count for _, count in files)
        has_failed = not test_count
        for run in as_completed([pool.submit(run_file, number) for number in range(len(files))]):
            has_passed, has_notes, output = run.result()
            has_failed = has_failed or not has_passed
            if has_notes or not has_passed:
                print(output, file=sys.stderr, flush=True)
    # A process can still crash after its last test.
    has_failed = has_failed or any(process.exitcode for process in processes)
    print(f"{test_count} tests: {'FAILED' if has_failed else 'OK'}")
    return has_failed


if __name__ == "__main__":
    try:
        has_failed = main()
    except SystemExit as error:
        # Its exit code can be 0, which would look like a pass.
        raise RuntimeError("a test file called sys.exit, so some tests didn't run") from error
    sys.exit(has_failed)
