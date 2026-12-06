"""M6 freeze (Decision 92): write eval/m6_freeze_manifest.json from the commit tagged `m6-freeze`.

  git tag m6-freeze <commit>   # the commit to freeze
  python eval/freeze.py        # hashes every system file AS STORED AT THE TAG -> manifest

Hashes are read from the tagged commit (`git show m6-freeze:<path>`), not from the working tree, so the tag
can sit on an earlier commit than the freeze tooling itself. System files are those `run_eval.is_system_path`
accepts (src/evident/*.py, both prompts, the knowledge YAMLs, baselines/*.py, config.yaml); eval-side files
are not hashed. eval/run_eval.py refuses test and oot runs unless the working tree is clean and every
system-file hash in the working tree equals this manifest. A freeze is written once.
All data is synthetic. Not medical advice.
"""

import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.run_eval import FREEZE_MANIFEST, FREEZE_TAG, file_hashes, is_system_path  # noqa: E402


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def hashes_at(ref: str) -> dict[str, str]:
    names = git_bytes("ls-tree", "-r", "--name-only", ref).decode().splitlines()
    return {n: hashlib.sha256(git_bytes("show", f"{ref}:{n}")).hexdigest() for n in sorted(names) if is_system_path(n)}


def main() -> None:
    if FREEZE_MANIFEST.exists():
        sys.exit(f"{FREEZE_MANIFEST.relative_to(ROOT)} already exists; a freeze is written once")
    try:
        commit = git_bytes("rev-list", "-n", "1", FREEZE_TAG).decode().strip()
    except subprocess.CalledProcessError:
        sys.exit(f"tag {FREEZE_TAG} does not exist")
    files = hashes_at(commit)
    now = file_hashes()
    differ = sorted(f for f in set(now) | set(files) if now.get(f) != files.get(f))
    if differ:
        sys.exit(f"working-tree system files differ from {FREEZE_TAG}: {differ}; not writing a manifest")
    manifest = {"tag": FREEZE_TAG, "commit": commit, "created": datetime.now().isoformat(timespec="seconds"),
                "files": files}
    FREEZE_MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"{FREEZE_MANIFEST.relative_to(ROOT)}: {len(files)} system files at {FREEZE_TAG} ({commit[:7]})")


if __name__ == "__main__":
    main()
