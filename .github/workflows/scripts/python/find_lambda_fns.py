import glob
import json
import os
import subprocess
import tomllib

# Shared inputs are bundled into every zip, so a change here affects every function.
shared = ["lambda/common", "pyproject.toml", "uv.lock", "Makefile"]
fns = []

for path in sorted(glob.glob("lambda/functions/**/pyproject.toml", recursive=True)):
    with open(path, "rb") as f:
        name = tomllib.load(f)["project"]["name"]

    fn_dir = os.path.dirname(path)

    diff = subprocess.run(
        [
            "git",
            "diff",
            "--quiet",
            f"{os.environ['BASE']}...{os.environ['HEAD']}",
            "--",
            *shared,
            fn_dir,
        ]
    )

    if diff.returncode != 0:
        fns.append(name)

print(f"fns={json.dumps(fns)}")
