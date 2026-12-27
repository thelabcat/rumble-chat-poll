"""Build the Rumble Chat Poll Windows EXE or Linux executable with PyInstaller.

Usage (from the repo root, with requirements and PyInstaller already installed):

    python .github/scripts/build_exe.py rumble-chat-poll-win-x86_64
    python .github/scripts/build_exe.py rumble-chat-poll-linux-x86_64

The file lands in dist-exe/ (leave .exe off the name, PyInstaller adds it on
Windows). config_template.toml is bundled so the first launch can copy it to
config.toml beside the executable.

S.D.G.
"""

import os
import sys

import PyInstaller.__main__

REPO = os.getcwd()
SEP = os.pathsep  # PyInstaller wants SRC<SEP>DEST, and the separator is ; on Windows


def main(name: str) -> None:
    template = os.path.join(REPO, "config_template.toml")
    script = os.path.join(REPO, "rumble_chat_poll.pyw")
    if not os.path.exists(template):
        sys.exit("Missing bundled config template " + template)
    if not os.path.exists(script):
        sys.exit("Missing program script " + script)

    args = [
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name", name,
        "--add-data", template + SEP + ".",
        "--collect-submodules", "cocorum",
        "--distpath", os.path.join(REPO, "dist-exe"),
        "--workpath", os.path.join(REPO, "build-exe"),
        "--specpath", os.path.join(REPO, "build-exe"),
        script,
    ]
    print("PyInstaller args:", args)
    PyInstaller.__main__.run(args)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
