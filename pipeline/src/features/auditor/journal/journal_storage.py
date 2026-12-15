"""
Trusted-controller Git reservation store; never runs inference.

Use an isolated temporary bare SHA-256 repository per controller transaction.
The exact remote, ref and genesis come from reviewed composition. No credentials in command
arguments, no checkout, no automatic retries and no missing-state bootstrap.
Only metadata that has separately been approved for publication may be sent.
"""

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..auditor_utils import HEX, ValidationError, digest, encode, require, utc
from ..models.infrastructure_model import JournalConfiguration
from ..models.receipt_model import MAX_RESULT_BYTES
from .journal_model import (
    JournalState,
    close_batch,
    create_initial_state,
    get_batch_state,
    get_journal_state,
    index_state,
    is_terminal,
    verify_transition,
)

FILE = "reservations.json"
PROFILE_FILE = "profile.json"
MAX_STATE_BYTES = 1_000_000


@dataclass(frozen=True)
class JournalChecks:
    identity: Callable
    result: Callable
    activation: Callable
    finalize_inventory: Callable
    max_artifact_bytes: int


class JournalStorage:
    def __init__(self, *, checks: JournalChecks, configuration: JournalConfiguration):
        require(type(configuration) is JournalConfiguration, "store_configuration")
        self.checks = checks
        self._configuration = configuration
        require(
            configuration.experiment_directory is not None
            and configuration.activation_path is not None,
            "store_execution_contract",
        )
        require(
            type(checks) is JournalChecks
            and callable(checks.identity)
            and callable(checks.result)
            and callable(checks.activation)
            and callable(checks.finalize_inventory)
            and type(checks.max_artifact_bytes) is int
            and checks.max_artifact_bytes > 0,
            "store_checks",
        )

    @property
    def configuration(self):
        return self._configuration

    @property
    def remote(self):
        return str(self.configuration.remote)

    @property
    def genesis(self):
        return self.configuration.genesis

    @property
    def ref(self):
        return self.configuration.ref

    @property
    def read_only(self):
        return self.configuration.read_only

    def _run_git(self, directory, *args, input_bytes=None):
        try:
            p = subprocess.run(
                [
                    "git",
                    "-C",
                    str(directory),
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "user.name=Auditor reservation controller",
                    "-c",
                    "user.email=reservation-controller@users.noreply.github.com",
                    *args,
                ],
                input=input_bytes,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=self.configuration.git_timeout_seconds,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ValidationError("git_operation_unknown") from None
        # Never propagate raw git stderr or credential-helper diagnostics.
        require(p.returncode == 0, "git_operation_rejected")
        return p.stdout

    def _path(self, name):
        return self.configuration.experiment_directory + "/" + name

    def _tree_entries(self, directory, sha):
        """Read exact paths, modes, object types and IDs without Git quoting."""
        raw = self._run_git(directory, "ls-tree", "-r", "-z", sha)
        require(not raw or raw.endswith(b"\0"), "store_tree")
        entries = {}
        for record in raw.split(b"\0")[:-1]:
            metadata, separator, path = record.partition(b"\t")
            require(separator and path and path not in entries, "store_tree")
            entries[path] = metadata
        return entries

    def _managed_blob(self, entries, path):
        return entries.get(path.encode(), b"").startswith(b"100644 blob ")

    def _frozen_entries(self, directory):
        """All genesis files except the journal are immutable until terminal."""
        frozen = self._tree_entries(directory, self.genesis)
        journal_path = self._path(FILE).encode()
        require(journal_path in frozen, "store_tree")
        del frozen[journal_path]
        profile = frozen.get(self._path(PROFILE_FILE).encode())
        require(
            profile == b"100644 blob " + self.configuration.profile_blob.encode(),
            "store_profile_binding",
        )
        owner = self.configuration.experiment_directory.encode() + b"/"
        path = self._path("infrastructure.json")
        require(self._managed_blob(frozen, path), "store_infrastructure_binding")
        raw = self._run_git(directory, "show", self.genesis + ":" + path)
        require(
            0 < len(raw) <= 100_000 and digest(raw) == self.configuration.infrastructure_sha256,
            "store_infrastructure_binding",
        )
        require(self.configuration.activation_path.encode() not in frozen, "store_genesis_state")
        require(
            not any(
                path.startswith(owner + b"result-")
                or path in (owner + b"manifest.json", owner + b"authorization.json")
                for path in frozen
            ),
            "store_genesis_state",
        )
        return frozen

    def _replace_tree_files(self, directory, head, replacements):
        """Update only designated regular files using an isolated bare Git index."""
        self._run_git(directory, "read-tree", head)
        records = []
        for path, data in replacements.items():
            if data is None:
                records.append(b"0 " + b"0" * 64 + b"\t" + path.encode() + b"\0")
                continue
            blob = (
                self._run_git(directory, "hash-object", "-w", "--stdin", input_bytes=data)
                .decode()
                .strip()
            )
            require(HEX.fullmatch(blob), "store_tree")
            records.append(b"100644 " + blob.encode() + b"\t" + path.encode() + b"\0")
        self._run_git(
            directory, "update-index", "-z", "--index-info", input_bytes=b"".join(records)
        )
        return self._run_git(directory, "write-tree").decode().strip()

    def _verify_tree_changes(self, directory, previous, following, paths):
        raw = self._run_git(
            directory,
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "--no-renames",
            "-r",
            "-t",
            "-z",
            previous,
            following,
        )
        require(not raw or raw.endswith(b"\0"), "store_tree")
        changed = raw.split(b"\0")[:-1]
        # Include tree nodes: an injected empty subtree is not visible in
        # a leaf-only diff. Only ancestors of the exact allowed paths change.
        expected = set()
        for path in paths:
            parts = path.split("/")
            expected.update("/".join(parts[:i]).encode() for i in range(1, len(parts) + 1))
        require(
            len(changed) == len(set(changed)) and set(changed) == expected, "store_tree_changes"
        )

    def _read_state(self, directory, sha):
        require(isinstance(sha, str) and HEX.fullmatch(sha), "store_head")
        entries = self._tree_entries(directory, sha)
        path = self._path(FILE)
        require(self._managed_blob(entries, path), "store_tree")
        frozen = self._frozen_entries(directory)
        require(
            all(entries.get(name) == metadata for name, metadata in frozen.items()),
            "store_frozen_tree",
        )
        raw = self._run_git(directory, "show", sha + ":" + path)
        require(len(raw) <= MAX_STATE_BYTES, "store_size")
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValidationError("store_json") from None
        require(raw == encode(value) or raw == encode(value) + b"\n", "store_encoding")
        index_state(value, identity_check=self.checks.identity)
        expected = {path.encode(), *frozen}
        for batch in value["batches"]:
            if "result" not in batch:
                continue
            r = batch["result"]
            name = self._path("result-" + r["bundle_sha256"] + ".json")
            require(
                name.encode() not in expected and self._managed_blob(entries, name),
                "store_result_missing",
            )
            expected.add(name.encode())
            data = self._run_git(directory, "show", sha + ":" + name)
            require(
                len(data) <= MAX_RESULT_BYTES and digest(data) == r["bundle_sha256"],
                "store_result_digest",
            )
            bundle = json.loads(data)
            require(
                data == encode(bundle)
                and self.checks.result(bundle, batch, r["claim_commit"]) == r["totals"],
                "store_result_binding",
            )
            require(
                all(
                    row["finished_at"] is None or utc(row["finished_at"]) <= utc(r["recorded_at"])
                    for row in bundle["ledger"]
                ),
                "store_result_time",
            )
        activation = self.configuration.activation_path
        if activation.encode() in entries:
            require(self._managed_blob(entries, activation), "store_tree")
            expected.add(activation.encode())
        manifest = self._path("manifest.json")
        authorization = self._path("authorization.json")
        if manifest.encode() in entries:
            require(
                len(value["batches"]) == 1
                and is_terminal(value["batches"][0])
                and activation.encode() not in entries
                and self._managed_blob(entries, manifest)
                and self._managed_blob(entries, authorization),
                "store_finalized_state",
            )
            expected.update((manifest.encode(), authorization.encode()))
        require(set(entries) == expected, "store_tree")
        return value

    def _finalized(self, directory, sha):
        return bool(
            self._run_git(directory, "ls-tree", "-z", sha, "--", self._path("manifest.json"))
        )

    def _inventory_replacements(self, directory, head, state, *, approval=None, authorization=None):
        """Generate the owning inventory from exact terminal blobs, never a worktree."""
        require(
            len(state["batches"]) == 1 and is_terminal(state["batches"][0]),
            "store_finalization_terminal",
        )
        require(not self._finalized(directory, head), "store_finalized")
        batch = state["batches"][0]
        history = (
            self._run_git(
                directory, "rev-list", "--first-parent", "--reverse", self.genesis + ".." + head
            )
            .decode()
            .splitlines()
        )
        require(len(history) >= 2, "store_finalization_history")
        reservation = history[0]
        activation_path = self.configuration.activation_path
        has_activation = bool(self._activation_entry(directory, head))
        if has_activation:
            raw = self._run_git(directory, "show", head + ":" + activation_path)
            require(
                approval is None and (authorization is None or authorization == raw),
                "store_finalization_authorization",
            )
            activation_sha = history[1]
        else:
            require(
                "claim" not in batch and (approval is None) != (authorization is None),
                "store_finalization_authorization",
            )
            if authorization is None:
                # The exact approved plan is reconstructed and checked by the
                # same activation validator at the original reservation time.
                require(
                    isinstance(approval, dict) and set(approval) == {"approval", "plan"},
                    "store_finalization_authorization",
                )
                authorization = encode({**approval, "reservation_commit": reservation})
            raw = authorization
            activation_sha = None
        self.checks.activation(raw, reservation, batch)
        if "claim" in batch:
            require(
                batch["claim"]["reservation_commit"] == reservation
                and batch["claim"]["activation_sha"] == activation_sha,
                "store_finalization_authorization",
            )
        owner = self.configuration.experiment_directory
        _, _, study, _, experiment = owner.split("/")
        provenance = {
            "reviewed_revision": self.genesis,
            "reservation_commit": reservation,
            "activation_sha": activation_sha,
            "terminal_commit": head,
            "experiment_ref": self.ref,
            "execution_authorized": False,
        }
        roles = {
            "profile.json": "profile",
            "infrastructure.json": "infrastructure",
            FILE: "journal-state",
            "authorization.json": "authorization",
        }
        # Use the existing inventory writer in an isolated materialization of
        # only the owning directory. No frozen bytes are rewritten in Git.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifacts = {}

            def add(name, data, role):
                require(
                    0 < len(data) <= self.checks.max_artifact_bytes, "store_finalization_artifact"
                )
                target = root / owner / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(data)
                artifacts[name] = (role, digest(data))

            for path, metadata in sorted(self._tree_entries(directory, head).items()):
                if not path.startswith(owner.encode() + b"/"):
                    continue
                require(metadata.startswith(b"100644 blob "), "store_finalization_artifact")
                name = path.decode("utf-8").removeprefix(owner + "/")
                require(
                    all(part not in ("", ".", "..") for part in name.split("/"))
                    and "\\" not in name,
                    "store_finalization_artifact",
                )
                size = int(
                    self._run_git(directory, "cat-file", "-s", head + ":" + path.decode()).decode()
                )
                require(0 < size <= self.checks.max_artifact_bytes, "store_finalization_artifact")
                data = self._run_git(directory, "show", head + ":" + path.decode())
                add(
                    name,
                    data,
                    roles.get(name, "result" if name.startswith("result-") else "frozen-input"),
                )
            add("authorization.json", raw, "authorization")
            try:
                self.checks.finalize_inventory(
                    root, study, experiment, artifacts, provenance=provenance
                )
            except (OSError, ValueError, TypeError) as exc:
                raise ValidationError("store_finalization_inventory") from exc
            manifest = (root / owner / "manifest.json").read_bytes()
        replacements = {
            self._path("manifest.json"): manifest,
            self._path("authorization.json"): raw,
        }
        if has_activation:
            replacements[activation_path] = None
        return replacements

    def _activation_entry(self, directory, sha):
        path = self.configuration.activation_path
        return self._run_git(directory, "ls-tree", "-z", sha, "--", path)

    def _verify_history_step(self, directory, previous_sha, previous, sha, candidate):
        require(
            self._run_git(directory, "rev-list", "--parents", "-n", "1", sha).decode().split()
            == [sha, previous_sha],
            "store_history",
        )
        activation = self.configuration.activation_path
        reservation_parent = previous_sha
        before = self._activation_entry(directory, previous_sha)
        after = self._activation_entry(directory, sha)
        batches = previous["batches"]
        require(not self._finalized(directory, previous_sha), "store_finalized")
        stage = get_journal_state(previous, activation_present=bool(before))
        if self._finalized(directory, sha):
            require(candidate == previous and not after, "store_finalized_state")
            get_journal_state(candidate, finalized=True)
            raw = self._run_git(directory, "show", sha + ":" + self._path("authorization.json"))
            replacements = self._inventory_replacements(
                directory, previous_sha, previous, authorization=raw
            )
            self._verify_tree_changes(directory, previous_sha, sha, replacements)
            for path, data in replacements.items():
                if data is not None:
                    require(
                        self._run_git(directory, "show", sha + ":" + path) == data,
                        "store_finalization_binding",
                    )
            return digest(encode(candidate))
        if not before and after:
            require(
                candidate == previous
                and len(batches) == 1
                and stage is JournalState.RESERVED
                and batches[-1]["revision"] == self.genesis,
                "store_activation_transition",
            )
            config = self._run_git(directory, "show", sha + ":" + activation)
            message = self.checks.activation(config, previous_sha, batches[-1])
            actual = self._run_git(directory, "show", "-s", "--format=%B", sha)
            require(actual.rstrip(b"\n") == message.encode(), "store_activation_message")
            self._verify_tree_changes(directory, previous_sha, sha, {activation})
            return digest(encode(candidate))
        require(before == after, "store_activation_transition")
        if len(candidate["batches"]) > len(batches):
            require(
                stage is JournalState.UNRESERVED
                and not before
                and previous_sha == self.genesis
                and candidate["batches"][-1]["revision"] == self.genesis,
                "store_reservation_revision",
            )
        elif (
            batches
            and "claim" not in batches[-1]
            and candidate["batches"]
            and "claim" in candidate["batches"][-1]
        ):
            claim = candidate["batches"][-1]["claim"]
            require(
                bool(before) and claim["activation_sha"] == previous_sha, "store_claim_activation"
            )
            reservation_parent = claim["reservation_commit"]
            require(
                self._run_git(directory, "rev-list", "--parents", "-n", "1", previous_sha)
                .decode()
                .split()
                == [previous_sha, reservation_parent],
                "store_claim_activation",
            )
        state_hash = verify_transition(
            previous,
            candidate,
            previous_commit=reservation_parent,
            identity_check=self.checks.identity,
        )
        paths = {self._path(FILE)}
        old_results = {b["result"]["bundle_sha256"] for b in previous["batches"] if "result" in b}
        paths.update(
            self._path("result-" + b["result"]["bundle_sha256"] + ".json")
            for b in candidate["batches"]
            if "result" in b and b["result"]["bundle_sha256"] not in old_results
        )
        self._verify_tree_changes(directory, previous_sha, sha, paths)
        return state_hash

    def _read_head(self, directory):
        out = (
            self._run_git(directory, "ls-remote", "--exit-code", "--refs", self.remote, self.ref)
            .decode()
            .splitlines()
        )
        require(len(out) == 1, "store_ref")
        parts = out[0].split("\t")
        require(len(parts) == 2 and parts[1] == self.ref and HEX.fullmatch(parts[0]), "store_ref")
        return parts[0]

    def _check_dev(self, directory):
        """Reject an experiment ID already retained in the current dev inventory."""
        self._run_git(
            directory,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            self.remote,
            "refs/heads/dev:refs/yggdrasil/dev",
        )
        dev = self._run_git(directory, "rev-parse", "refs/yggdrasil/dev").decode().strip()
        require(HEX.fullmatch(dev), "store_dev_head")
        current = (
            self._run_git(
                directory, "ls-remote", "--exit-code", "--refs", self.remote, "refs/heads/dev"
            )
            .decode()
            .strip()
        )
        require(current == dev + "\trefs/heads/dev", "store_dev_head")
        experiment_id = self.configuration.experiment_directory.rsplit("/", 1)[-1].encode()
        for path in self._tree_entries(directory, dev):
            parts = path.split(b"/")
            require(
                not (
                    len(parts) >= 6
                    and parts[0:2] == [b"data", b"studies"]
                    and parts[3:5] == [b"experiments", experiment_id]
                ),
                "store_experiment_already_persisted",
            )

    def _load(self, directory):
        self._run_git(directory, "init", "--bare", "--object-format=sha256")
        self._run_git(
            directory, "fetch", "--no-tags", "--no-recurse-submodules", self.remote, self.ref
        )
        head = self._run_git(directory, "rev-parse", "FETCH_HEAD").decode().strip()
        require(HEX.fullmatch(head) and self._read_head(directory) == head, "store_head_changed")
        # The independently pinned genesis is the trust boundary. Its earlier
        # Git ancestry is not journal history; verify every transition after it.
        base = self._read_state(directory, self.genesis)
        require(base == create_initial_state(), "store_genesis_state")
        history = (
            self._run_git(
                directory, "rev-list", "--first-parent", "--reverse", self.genesis + ".." + head
            )
            .decode()
            .splitlines()
        )
        current = self.genesis
        state = base
        for sha in history:
            next_state = self._read_state(directory, sha)
            self._verify_history_step(directory, current, state, sha, next_state)
            current, state = sha, next_state
        require(current == head, "store_history")
        if not self._finalized(directory, head):
            self._check_dev(directory)
        return head, state

    def read(self):
        """Fresh protected-ref snapshot with all transitions checked."""
        with tempfile.TemporaryDirectory() as directory:
            return self._load(directory)

    def read_reservation(self, expected, *, activation_sha):
        """Read the reserved parent of the exact current activation or claim."""
        require(isinstance(expected, str) and HEX.fullmatch(expected), "gate_journal_head")
        with tempfile.TemporaryDirectory() as directory:
            head, state = self._load(directory)
            require(
                isinstance(activation_sha, str)
                and HEX.fullmatch(activation_sha)
                and activation_sha != expected,
                "gate_journal_head",
            )
            require(
                self._run_git(directory, "rev-list", "--parents", "-n", "1", activation_sha)
                .decode()
                .split()
                == [activation_sha, expected],
                "gate_journal_head",
            )
            before = self._read_state(directory, expected)
            if head == activation_sha:
                require(
                    state == before
                    and bool(self._activation_entry(directory, head))
                    and not self._activation_entry(directory, expected),
                    "gate_journal_head",
                )
            else:
                require(
                    self._run_git(directory, "rev-list", "--parents", "-n", "1", head)
                    .decode()
                    .split()
                    == [head, activation_sha],
                    "gate_journal_head",
                )
                require(
                    bool(state["batches"])
                    and get_batch_state(state["batches"][-1]) is JournalState.CLAIMED
                    and state["batches"][-1]["claim"]["activation_sha"] == activation_sha
                    and state["batches"][-1]["claim"]["reservation_commit"] == expected,
                    "academic_claim_missing",
                )
            return expected, before

    def activate(self, config, *, expected_head, publication_approved=False):
        """Publish the one activation commit, never a claim or execution grant."""
        require(not self.read_only, "store_probe_read_only")
        require(publication_approved is True, "publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            require(
                len(previous["batches"]) == 1
                and get_journal_state(
                    previous, activation_present=bool(self._activation_entry(directory, head))
                )
                is JournalState.RESERVED,
                "store_activation_transition",
            )
            message = self.checks.activation(config, head, previous["batches"][-1])
            sha, state_hash = self._publish(
                directory, head, previous, previous, message, activation_config=config
            )
            return {"activation_sha": sha, "reservation_commit": head, "state_sha256": state_hash}

    def publish_transition(self, *, expected_head, publication_approved, build, message):
        """
        Atomically publish a caller-validated domain transition and verify readback.

        This is a persistence operation, not an authorization grant. The application
        callback must verify execution authority before constructing a candidate.
        """
        require(not self.read_only, "store_probe_read_only")
        require(publication_approved is True, "publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            candidate, bundle, result = build(head, previous)
            sha, state_hash = self._publish(
                directory, head, previous, candidate, message, bundle=bundle
            )
            return result, sha, state_hash

    def close(self, *, expected_head, reason, publication_approved=False):
        """Explicit abandonment; never release budget or permit a replay."""

        def build(head, previous):
            return (
                close_batch(previous, reason=reason, identity_check=self.checks.identity),
                None,
                None,
            )

        _, sha, state_hash = self.publish_transition(
            expected_head=expected_head,
            publication_approved=publication_approved,
            build=build,
            message="Close abandoned auditor batch",
        )
        return {"closure_commit": sha, "state_sha256": state_hash}

    def read_result(self, bundle_sha256):
        require(isinstance(bundle_sha256, str) and HEX.fullmatch(bundle_sha256), "result_digest")
        with tempfile.TemporaryDirectory() as directory:
            head, state = self._load(directory)
            require(
                any(
                    b.get("result", {}).get("bundle_sha256") == bundle_sha256
                    for b in state["batches"]
                ),
                "store_result_missing",
            )
            return json.loads(
                self._run_git(
                    directory, "show", head + ":" + self._path("result-" + bundle_sha256 + ".json")
                )
            )

    def finalize_inventory(self, *, expected_head, approval=None, publication_approved=False):
        """Publish the terminal inventory and retire active metadata in one CAS."""
        require(not self.read_only, "store_probe_read_only")
        require(publication_approved is True, "publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            replacements = self._inventory_replacements(
                directory, head, previous, approval=approval
            )
            sha, state_hash = self._publish(
                directory,
                head,
                previous,
                previous,
                "Finalize experiment inventory",
                inventory=replacements,
            )
            return {
                "finalization_commit": sha,
                "state_sha256": state_hash,
                "manifest_sha256": digest(replacements[self._path("manifest.json")]),
            }

    def _publish(
        self,
        directory,
        head,
        previous,
        candidate,
        message,
        *,
        bundle=None,
        activation_config=None,
        inventory=None,
    ):
        require(not self.read_only, "store_probe_read_only")
        require(not self._finalized(directory, head), "store_finalized")
        if inventory is not None:
            require(bundle is None and activation_config is None, "store_finalization_binding")
            replacements = inventory
        elif activation_config is not None:
            require(bundle is None, "store_activation_configuration")
            replacements = {self.configuration.activation_path: activation_config}
        else:
            raw = encode(candidate)
            require(len(raw) <= MAX_STATE_BYTES, "store_size")
            replacements = {self._path(FILE): raw}
            if bundle is not None:
                data = encode(bundle)
                replacements[self._path("result-" + digest(data) + ".json")] = data
        tree = self._replace_tree_files(directory, head, replacements)
        sha = (
            self._run_git(directory, "commit-tree", tree, "-p", head, "-m", message)
            .decode()
            .strip()
        )
        # The commit has exactly one parent, the reviewed expected head.
        # Lease rejects a changed or deleted ref, including rollback.
        # No unconditional force push or alternate ref is permitted.
        require(
            self._run_git(directory, "rev-list", "--parents", "-n", "1", sha).decode().split()
            == [sha, head],
            "store_history",
        )
        # Validate the complete candidate tree and its receipts locally before
        # publishing. A post-push check alone cannot undo an invalid commit.
        require(self._read_state(directory, sha) == candidate, "store_candidate_state")
        state_hash = self._verify_history_step(directory, head, previous, sha, candidate)
        self._check_dev(directory)
        self._run_git(
            directory,
            "push",
            "--force-with-lease=" + self.ref + ":" + head,
            self.remote,
            sha + ":" + self.ref,
        )
        require(self._read_head(directory) == sha, "store_readback_changed")
        require(self._read_state(directory, sha) == candidate, "store_readback_state")
        return sha, state_hash
