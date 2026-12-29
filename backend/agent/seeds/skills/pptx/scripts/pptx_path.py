# Modified by SYNAPSE AI SAS from Anthropic's pptx skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
"""Print the absolute path of the project's Node ``node_modules`` folder.

The app passes the root of the project in ``SYNAPSE_PROJECT_ROOT`` to every
subprocess a tool runs; the packages live in ``<root>/backend/node_modules``.
The path is printed with forward slashes so it can be pasted into a JS
``require`` string on Windows as well (``require("<ruta>/pptxgenjs")``).
Verifies that ``pptxgenjs`` is present; sharp, react, react-dom and
react-icons live in the same folder.

Exit code 0 when the module is found, 1 when it is missing (the agent can
then fall back to ``npm install pptxgenjs``).
"""

import os
import sys
from pathlib import Path


def main() -> int:
    """Print the absolute path of the project's ``node_modules`` folder.

    Returns:
        Process exit code: 0 when ``pptxgenjs`` is found, 1 otherwise.
    """
    root = os.environ.get("SYNAPSE_PROJECT_ROOT")
    if not root:
        print("Error: SYNAPSE_PROJECT_ROOT is not set.", file=sys.stderr)
        return 1
    modules = Path(root) / "backend" / "node_modules"
    if not (modules / "pptxgenjs" / "package.json").is_file():
        print(
            f"Error: pptxgenjs not found in {modules.as_posix()}",
            file=sys.stderr,
        )
        return 1
    print(modules.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
