from __future__ import annotations

import sys


def main() -> int:
    cli_flags = {
        "-h",
        "--help",
        "--list-targets",
        "--audit",
        "--audit-folder",
        "--mods-dir",
        "--no-clamav",
        "--json",
        "--install",
    }
    if any(argument.split("=", 1)[0] in cli_flags for argument in sys.argv[1:]):
        from .cli import main as cli_main

        return cli_main()

    from .application import main as application_main

    return application_main()


if __name__ == "__main__":
    raise SystemExit(main())
