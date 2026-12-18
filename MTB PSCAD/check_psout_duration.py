"""
check_psout_duration.py

Check the actual simulated-time extent of every PSCAD .psout file
in a folder and compare it with the expected PSCAD simulation duration.

Usage:
    python check_psout_duration.py "C:\\path\\to\\build_folder" 999

Example:
    python check_psout_duration.py "C:\\...\\SimpleSolarFarm.ifx24" 999
"""

import sys
from pathlib import Path
import mhi.pscad



def get_time_range(psout_path: Path):
    """Return first and last simulation time from a PSOUT file."""
    out = mhi.pscad.PSOUT(str(psout_path))

    # The exact PSOUT API can differ between versions, so inspect the
    # Root/Main object used by the MTB project's process_psout.py.
    root = out.Root.Main

    # Find a signal/trace with a time vector. Prefer the first available
    # signal and use its time array.
    def walk(node, path="Root/Main"):
        try:
            children = node.children
        except Exception:
            children = []

        for child in children:
            yield child, path

            try:
                child_name = getattr(child, "name", None) or getattr(child, "Name", None)
            except Exception:
                child_name = None

            next_path = f"{path}/{child_name}" if child_name else path

            try:
                yield from walk(child, next_path)
            except Exception:
                pass

    # First try common PSOUT time access patterns.
    candidates = []

    try:
        candidates.append(root.time)
    except Exception:
        pass

    try:
        candidates.append(root.Time)
    except Exception:
        pass

    for obj in candidates:
        try:
            values = list(obj)
            if len(values) >= 2:
                return float(values[0]), float(values[-1])
        except Exception:
            pass

    # Fall back to the first accessible trace.
    for child, _ in walk(root):
        for attr in ("time", "Time", "trace"):
            try:
                value = getattr(child, attr)
                if callable(value):
                    value = value()
                if hasattr(value, "time"):
                    value = value.time
                values = list(value)
                if len(values) >= 2:
                    return float(values[0]), float(values[-1])
            except Exception:
                continue

    raise RuntimeError(
        "Could not locate a time vector using the installed mhi.psout API."
    )


def main():
    if len(sys.argv) < 2:
        print("Usage: python check_psout_duration.py <folder> [expected_duration_seconds]")
        sys.exit(2)

    folder = Path(sys.argv[1])

    if not folder.is_dir():
        print(f"ERROR: Folder does not exist: {folder}")
        sys.exit(2)

    expected = None
    if len(sys.argv) >= 3:
        expected = float(sys.argv[2])

    files = sorted(folder.glob("*.psout"))

    if not files:
        print(f"No .psout files found in: {folder}")
        sys.exit(1)

    print()
    print("=" * 78)
    print("PSCAD PSOUT SIMULATION-DURATION CHECK")
    print("=" * 78)
    print(f"Folder: {folder}")
    if expected is not None:
        print(f"Expected duration: {expected:g} s")
    print()

    for psout in files:
        try:
            start, end = get_time_range(psout)
            duration = end - start

            if expected is None:
                status = "TIME READ SUCCESSFULLY"
            else:
                # Allow a small numerical tolerance.
                tolerance = max(0.01, expected * 1e-4)
                status = (
                    "COMPLETE"
                    if abs(end - expected) <= tolerance
                    else "INCOMPLETE"
                )

            print(f"File:       {psout.name}")
            print(f"Start time: {start:.6f} s")
            print(f"End time:   {end:.6f} s")
            print(f"Duration:   {duration:.6f} s")
            print(f"Status:     {status}")

            try:
                stat = psout.stat()
                print(f"File size:  {stat.st_size:,} bytes")
                print(f"Modified:   {__import__('datetime').datetime.fromtimestamp(stat.st_mtime)}")
            except Exception:
                pass

            print("-" * 78)

        except Exception as exc:
            print(f"File:       {psout.name}")
            print(f"Status:     ERROR")
            print(f"Reason:     {exc}")
            print("-" * 78)


if __name__ == "__main__":
    main()
