"""Run the security checks: the same ones, at the same versions, in every repo and on any machine.

    python3 _security.py scan        Leaked keys, packages with known problems, unsafe settings
    python3 _security.py workflows   GitHub workflows and shell scripts
    python3 _security.py audit       What a workflow could be made to do

Every repo keeps an exact copy of this file as ``_security.py``, so it is standard library only and
public: ``security_setup_problems`` (``testing/conventions.py``) fails a changed copy. Each tool is
one exact version, checked against its checksum, kept in the user's cache folder.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

GITHUB = "https://github.com"
# Where each release is, up to the part that names the machine
RELEASES = {
    "osv-scanner": f"{GITHUB}/google/osv-scanner/releases/download/v2.8.1/osv-scanner_",
    "trivy": f"{GITHUB}/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_",
    "actionlint": f"{GITHUB}/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_",
    "ghalint": f"{GITHUB}/suzuki-shunsuke/ghalint/releases/download/v1.6.0/ghalint_1.6.0_",
    "shellcheck": f"{GITHUB}/koalaman/shellcheck/releases/download/v0.12.0/shellcheck-v0.12.0.",
    "zizmor": f"{GITHUB}/zizmorcore/zizmor/releases/download/v1.33.1/zizmor-",
}
# Per machine: the file for it and its SHA-256
TOOLS = {
    "osv-scanner": {
        "linux-x86_64": (
            "linux_amd64",
            "57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f",
        ),
        "linux-arm64": (
            "linux_arm64",
            "883a9bd165b837e92a745ec87d7a307d663420009f553d1a78415a399a7d63fc",
        ),
        "darwin-arm64": (
            "darwin_arm64",
            "93c32a5854767fe0d99a5065ee082d9d9f62a20499b3dae2d0d7d21e62d84fe5",
        ),
    },
    "trivy": {
        "linux-x86_64": (
            "Linux-64bit.tar.gz",
            "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6",
        ),
        "linux-arm64": (
            "Linux-ARM64.tar.gz",
            "fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595",
        ),
        "darwin-arm64": (
            "macOS-ARM64.tar.gz",
            "83a0ed9b360e31c07b9bdfed3dadea01136f83fbe3b7f6f57112b2aa033783c5",
        ),
    },
    "actionlint": {
        "linux-x86_64": (
            "linux_amd64.tar.gz",
            "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
        ),
        "linux-arm64": (
            "linux_arm64.tar.gz",
            "325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6",
        ),
        "darwin-arm64": (
            "darwin_arm64.tar.gz",
            "aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f",
        ),
    },
    "ghalint": {
        "linux-x86_64": (
            "linux_amd64.tar.gz",
            "eda1af79c1a4a31c2de5831cd1333ad582fa6fa72015f8e9c1c4525d550c1d35",
        ),
        "linux-arm64": (
            "linux_arm64.tar.gz",
            "f9d8e20a75c934d21ee6ab1967eb79fa125237ef5633c6bfd03b27999c6a6cda",
        ),
        "darwin-arm64": (
            "darwin_arm64.tar.gz",
            "427acb85cb6cdda8828bf46643825b47cb46e6d2d5d3fa4f60b7bdfee194d2c7",
        ),
    },
    "shellcheck": {
        "linux-x86_64": (
            "linux.x86_64.tar.gz",
            "11b3672390576d2dc9d7172d52d51a90f917100b07e0f840a1a96bcc6bc9294e",
        ),
        "linux-arm64": (
            "linux.aarch64.tar.gz",
            "67c620344c90f87fe229844d537bc45499c9e6bb93efeb136d0ccf05b6f51aed",
        ),
        "darwin-arm64": (
            "darwin.aarch64.tar.gz",
            "c014f7e5f766d68c9ce6f2cd322f8c2b7e531dc7ad7f008b30ec76b6d606a307",
        ),
    },
    "zizmor": {
        "linux-x86_64": (
            "x86_64-unknown-linux-gnu.tar.gz",
            "3e6a301c7a820a2501915f5a9de8c0486da82bdec7965f068477538a98743d43",
        ),
        "linux-arm64": (
            "aarch64-unknown-linux-gnu.tar.gz",
            "aa487c792a7cbbe86e4f8dccd3b66de33b3b51813c090aaa0842d7ea08a3fc35",
        ),
        "darwin-arm64": (
            "aarch64-apple-darwin.tar.gz",
            "68516d45723aac36e9c87c47d56e8418009fcb919c6ceb44514d85b9d0c1c011",
        ),
    },
}
LOCKS = ("*uv.lock", "*bun.lock", "*package-lock.json", "*Cargo.lock", "*requirements.txt")
# Trivy skips these by default, and a key in a test or a README is as public as any other
EVERY_FILE = "disable-allow-rules: [examples, locale-dir, markdown, tests, vendor]\n"


def machine() -> str:
    """Return this machine as ``TOOLS`` names it."""
    processor = {"aarch64": "arm64", "amd64": "x86_64"}.get(platform.machine(), platform.machine())
    return f"{platform.system().lower()}-{processor}"


def tool(name: str) -> Path:
    """Return the tool's program, downloading and checking it the first time."""
    if machine() not in TOOLS[name]:
        sys.exit(f"{name}: no version for {machine()}")
    file, sha = TOOLS[name][machine()]
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "data-legion-tools"
    program = cache / f"{name}-{sha[:12]}"
    if program.exists():
        return program
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        archive = Path(folder) / "archive"
        with urllib.request.urlopen(RELEASES[name] + file, timeout=60) as response:
            archive.write_bytes(response.read())
        found = hashlib.sha256(archive.read_bytes()).hexdigest()
        if found != sha:
            sys.exit(f"{name}: the download's checksum is {found}, not {sha}")
        unpacked = Path(folder) / name
        if file.endswith(".tar.gz"):
            with tarfile.open(archive) as packed:
                member = next(m for m in packed if m.isfile() and Path(m.name).name == name)
                content = packed.extractfile(member)
                unpacked.write_bytes(content.read() if content else b"")
        else:
            archive.replace(unpacked)
        unpacked.chmod(0o755)
        # One step, so two runs at once never read half a program
        unpacked.replace(program)
    return program


def run(*command: object, **extra: str) -> bool:
    """Run a command and say whether it passed."""
    print("$", Path(str(command[0])).name, *command[1:], flush=True)
    done = subprocess.run([str(c) for c in command], env={**os.environ, **extra}, check=False)
    return done.returncode == 0


def tracked(*patterns: str) -> list[str]:
    """Return the repo's files that match."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", *patterns], capture_output=True, text=True, check=True
    )
    return [name for name in listed.stdout.split("\0") if name and Path(name).is_file()]


def packages() -> bool:
    """Look up every locked package, development ones too, for known problems."""
    locks = tracked(*LOCKS)
    if not locks:
        return True
    with tempfile.TemporaryDirectory() as folder:
        # Named outright, so a file beside a nested lock can't skip anything
        ignored = Path("osv-scanner.toml")
        if not ignored.exists():
            ignored = Path(folder) / "none.toml"
            ignored.touch()
        return run(
            tool("osv-scanner"),
            "scan",
            "source",
            f"--config={ignored}",
            *(f"--lockfile={lock}" for lock in locks),
        )


def scan() -> bool:
    """Look for leaked keys, packages with known problems, and unsafe Docker or Terraform."""
    passed = packages()
    with tempfile.TemporaryDirectory() as folder:
        # What git holds, as it is on disk: never a virtual environment or a local .env
        for name in tracked():
            copy = Path(folder) / "repo" / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(name, copy)
        settings = Path(folder) / "secrets.yaml"
        settings.write_text(EVERY_FILE)
        # Trivy reads a trivy.yaml it finds, which could skip anything
        nothing = Path(folder) / "trivy.yaml"
        nothing.touch()
        ignored = (
            ["--ignorefile", ".trivyignore.yaml"] if Path(".trivyignore.yaml").exists() else []
        )
        clean = run(
            tool("trivy"),
            "fs",
            "--quiet",
            "--scanners=secret,misconfig",
            f"--config={nothing}",
            "--severity=UNKNOWN,MEDIUM,HIGH,CRITICAL",
            "--exit-code=1",
            f"--secret-config={settings}",
            *ignored,
            Path(folder) / "repo",
        )
    return clean and passed


def workflows() -> bool:
    """Check the workflows, the scripts inside them, their names, and every shell script."""
    shellcheck = tool("shellcheck")
    passed = run(tool("actionlint"), "-color", f"-shellcheck={shellcheck}")
    # Time limits, permissions and secrets on each job
    passed &= run(tool("ghalint"), "run")
    passed &= run(tool("ghalint"), "run-action")
    passed &= run(sys.executable, ".github/scripts/check_workflow_names.py")
    scripts = tracked("*.sh")
    return (not scripts or run(shellcheck, "--norc", "--color=always", *scripts)) and passed


def audit() -> bool:
    """Check what a workflow could be made to do."""
    return run(tool("zizmor"), "--strict-collection", ".github")


def main() -> int:
    """Run the check named on the command line."""
    checks = {"scan": scan, "workflows": workflows, "audit": audit}
    if len(sys.argv) != 2 or sys.argv[1] not in checks:
        sys.exit(f"Name one check: {', '.join(checks)}")
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, check=True)
    os.chdir(top.stdout.decode().strip())
    return 0 if checks[sys.argv[1]]() else 1


if __name__ == "__main__":
    sys.exit(main())
