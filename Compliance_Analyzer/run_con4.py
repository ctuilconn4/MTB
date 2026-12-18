"""
Launcher - run from anywhere, no installation of the package needed:

    python run_con4.py "D:\\CON4\\XYZ_Solar\\Rev0"                       (folder holding PSSE\\ and PSCAD\\)
    python run_con4.py "D:\\CON4\\XYZ_Solar\\Rev0" --project project.json --label "Rev-0"

Without --out the report is written to <folder>\\CON4_Review\\.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from con4_analyzer.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
