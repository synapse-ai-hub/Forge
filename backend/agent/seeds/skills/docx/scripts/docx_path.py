# Modified by SYNAPSE AI SAS from Anthropic's docx skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
"""Print the absolute path of the ``docx`` Node module of the project.

The app passes the root of the project in ``SYNAPSE_PROJECT_ROOT`` to every
subprocess a tool runs; the module lives in ``<root>/backend/node_modules/docx``.
The path is printed with forward slashes so it can be pasted into a JS
``require`` string on Windows as well.

Exit code 0 when the module is found, 1 when it is missing (the agent can then
fall back to ``npm install docx``).
"""

import os
import sys
from pathlib import Path


def main() -> int:
    """Print the absolute path of the project's ``docx`` module.

    Returns:
        Process exit code: 0 when the module is found, 1 otherwise.
    """
    root = os.environ.get("SYNAPSE_PROJECT_ROOT")
    if not root:
        print("Error: SYNAPSE_PROJECT_ROOT is not set.", file=sys.stderr)
        return 1
    module = Path(root) / "backend" / "node_modules" / "docx"
    if not (module / "package.json").is_file():
        print(f"Error: docx module not found at {module.as_posix()}", file=sys.stderr)
        return 1
    print(module.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
