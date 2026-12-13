# Knowledge Pipeline

Imports academic standards, retrieves candidate correspondences and supports provisional scientific review. The initial dataset uses Washington and Virginia mathematics standards from Learning Commons v1.17.0. Neither candidates nor model decisions modify the canonical graph.

## Components

| Path | Responsibility |
|---|---|
| `src/sources.py` | Acquire and normalize source metadata |
| `src/matching.py` | Retrieve candidate correspondences |
| `src/review.py` | Build review tasks and context |
| `src/prepare_alignment.py` | Project tasks into the current scientific format |
| [`src/auditor/`](src/auditor/README.md) | Scientific review, bounded execution and evidence verification |
| [`src/experiment_storage.py`](src/experiment_storage.py) | Finalize reviewed experiment data and verify local inventories |
| `src/validate_*.py` | Validate pinned data and experiment metadata |
| `tests/` | Pipeline tests |

## Verify (offline)

From the repository root, with Python 3.12 and Git supporting SHA-256:

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m unittest discover -s pipeline/tests -p 'test_*.py' -v
python pipeline/src/validate_manifest.py
python pipeline/src/validate_data.py
```

[Knowledge Pipeline CI](../.github/workflows/knowledge-release-v01.yml) verifies a standalone snapshot without Git history. It includes the auditor tests. Ordinary CI candidates must not contain activation metadata or unregistered data files. Ordinary CI makes no inference requests and needs no auditor secret.

## Reconstruct (network)

Rebuild the pinned release in a temporary directory, without changing release files. Network reconstruction is explicit; the external source must remain available. Select a registered experiment ID to reconstruct its pinned profile and rehearse publication using fake transport only.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python -m auditor.tests.readiness_cli --experiment-id "$experiment_id"
python pipeline/src/reconstruct.py
```

In Actions, select **CI · Knowledge Pipeline**, run workflow with mode `reconstruct` and the registered experiment directory ID. Pushes and pull requests always use offline verification. Manual mode defaults to offline. Historical inventories without a supported profile cannot be reconstructed by this command; their evidence remains covered by offline checks.

## Prepare current alignment tasks

Keep the historical v0.1 generator and data unchanged. For a new reviewed experiment, project an explicitly selected local task packet into the current [academic alignment v2](src/auditor/protocols/academic_alignment.json) format. Pair identities derive from ordered left/right contexts.

```sh
export PYTHONPATH="$PWD/pipeline/src"
python pipeline/src/prepare_alignment.py --input "$input_tasks" \
  --expected-sha256 "$input_sha256" --left-key "$left_field" \
  --right-key "$right_field" --output "$new_tasks"
```

Use a new output file. Record input/output hashes and field mapping; pin the tasks, protocol, rights evidence and prepared requests in the new profile. Task preparation does not establish rights or authorize inference.

## Auditor verification and execution

See the [Auditor README](src/auditor/README.md) for composition, contracts, safety limits, the execution lifecycle and [profile reconstruction/rehearsal](src/auditor/README.md#testing). Profile rehearsal uses fake transport and is separate from reconstruction of release datasets. Live execution requires fresh review and approval; completed experiments cannot be replayed.

## Data and evidence

See the [Data README](../data/README.md) for storage ownership, domain layout, manifest resolution, integrity, source rights and research evidence.
