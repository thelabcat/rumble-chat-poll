"""Smoke test the built Rumble Chat Poll EXE or Linux executable.

Usage: python .github/scripts/smoke_test_exe.py dist-exe/rumble-chat-poll-win-x86_64.exe
       xvfb-run -a python .github/scripts/smoke_test_exe.py dist-exe/rumble-chat-poll-linux-x86_64

The frozen program copies config_template.toml from the PyInstaller extract
directory to config.toml beside the executable, then opens the API URL dialog
or the main window. This test copies the executable into an empty temporary
directory, starts it with that directory as the working directory, checks that
config.toml appears with the bundled template contents, checks that the
process is still running, and then stops it.

Copyright 2026 Wilbur Jaywright d.b.a. Marswide BGL.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

S.D.G.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time

IS_WINDOWS = sys.platform == "win32"
START_TIMEOUT_S = 60
SETTLE_S = 3
UNLOCK_TIMEOUT_S = 30


def read_text(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def stop(proc: subprocess.Popen) -> None:
    """Kill the program and its children: onefile programs start a child."""
    if IS_WINDOWS:
        # Kill the whole tree, even if the parent already exited: the child
        # keeps the .exe file locked on Windows while it runs.
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    elif proc.poll() is None:
        subprocess.run(["pkill", "-9", "-P", str(proc.pid)], capture_output=True)
        proc.kill()
    proc.wait()
    for pipe in (proc.stdout, proc.stderr):
        if pipe is not None:
            pipe.close()


def wait_until_unlocked(path: str) -> None:
    """On Windows, wait until no process has the file open any more."""
    if not IS_WINDOWS:
        return
    deadline = time.time() + UNLOCK_TIMEOUT_S
    while True:
        try:
            with open(path, "r+b"):
                return
        except PermissionError:
            if time.time() >= deadline:
                raise
            time.sleep(0.2)


def remove_work_dir(work: str) -> None:
    """Delete the temporary directory, retrying while Windows still locks a file in it."""
    deadline = time.time() + UNLOCK_TIMEOUT_S
    while True:
        try:
            shutil.rmtree(work)
            return
        except PermissionError:
            if time.time() >= deadline:
                raise
            time.sleep(0.2)


def fail_if_exited(proc: subprocess.Popen, when: str) -> None:
    code = proc.poll()
    if code is None:
        return
    stdout = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
    stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
    raise AssertionError(
        "The program exited "
        + when
        + " with code "
        + str(code)
        + ".\nstdout:\n"
        + stdout
        + "\nstderr:\n"
        + stderr
    )


def wait_for_config(proc: subprocess.Popen, config_path: str) -> None:
    deadline = time.time() + START_TIMEOUT_S
    while time.time() < deadline:
        fail_if_exited(proc, "before writing config.toml")
        if os.path.exists(config_path):
            return
        time.sleep(0.2)
    fail_if_exited(proc, "before writing config.toml")
    raise AssertionError(
        "config.toml was not created within "
        + str(START_TIMEOUT_S)
        + " s. The bundled config_template.toml was not found or copied."
    )


def main(exe: str) -> None:
    exe = os.path.abspath(exe)
    assert os.path.exists(exe), "No program at " + exe
    print("Testing", exe, os.path.getsize(exe), "bytes")

    repo_template = os.path.join(os.getcwd(), "config_template.toml")
    assert os.path.exists(repo_template), "Run this test from the repository root"
    wanted = read_text(repo_template)

    work = tempfile.mkdtemp()
    local_exe = os.path.join(work, os.path.basename(exe))
    try:
        shutil.copy2(exe, local_exe)
        if not IS_WINDOWS:
            os.chmod(local_exe, 0o755)

        config_path = os.path.join(work, "config.toml")
        assert not os.path.exists(config_path), "The temporary directory already has config.toml"
        assert not os.path.exists(os.path.join(work, "config_template.toml")), (
            "The temporary directory must not contain config_template.toml"
        )
        assert not os.path.exists(os.path.join(work, "api_url.txt")), (
            "The temporary directory must not contain api_url.txt"
        )

        proc = subprocess.Popen(
            [local_exe],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            wait_for_config(proc, config_path)
            got = read_text(config_path)
            assert got == wanted, (
                "config.toml does not match the bundled config_template.toml.\n"
                + "got: "
                + repr(got)
            )
            print("Bundled config_template.toml was copied to config.toml.")

            time.sleep(SETTLE_S)
            fail_if_exited(proc, "after writing config.toml")
            print("The program is still running after first-launch setup.")
        finally:
            stop(proc)
            wait_until_unlocked(local_exe)
    finally:
        remove_work_dir(work)

    print("All smoke tests passed.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
