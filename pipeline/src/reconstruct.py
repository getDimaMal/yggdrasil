"""Explicit read-only reconstruction of the pinned release via existing stages."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from validate_manifest import ROOT, MANIFEST, verify, require


def reconstruct(root=ROOT, *, run=subprocess.run):
    root = Path(root).resolve()
    raw = (root / MANIFEST).read_bytes()
    manifest = json.loads(raw)
    verify(root, manifest)
    with tempfile.TemporaryDirectory(prefix="ygg-reconstruct-") as directory:
        out = Path(directory)
        frameworks, matching, review = (out / stage for stage in ("frameworks", "matching", "review"))
        nodes, edges = (frameworks / name for name in ("framework_nodes.json", "hierarchy_edges.json"))

        def stage(name, *args):
            run([sys.executable, str(root / "pipeline/src" / (name + ".py")),
                 *map(str, args)], cwd=root, check=True)

        stage("sources", "--output", frameworks)
        stage("matching", "--case", nodes, "--output", matching)
        stage("review", "--case", nodes, "--edges", edges, "--matching", matching, "--output", review)
        verify(root, manifest, generated_root=out)
        for row in manifest["generated"]:
            require((out / row["stage"] / row["file"]).read_bytes()
                    == (root / row["path"]).read_bytes(), "reconstruction_bytes:" + row["id"])
    require((root / MANIFEST).read_bytes() == raw, "reconstruction_manifest_changed")
    verify(root, manifest)
    return {"byte_identical_rebuilt_files": len(manifest["generated"]),
            "git_history_required": False, "additional_provider_calls": 0}


if __name__ == "__main__":
    print(json.dumps(reconstruct(), sort_keys=True))
