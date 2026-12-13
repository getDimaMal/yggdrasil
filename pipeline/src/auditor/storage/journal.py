"""Trusted-controller Git reservation store; never runs inference.

Use an isolated temporary bare SHA-256 repository per controller transaction.
The exact remote, ref and genesis come from reviewed composition. No credentials in command
arguments, no checkout, no automatic retries and no missing-state bootstrap.
Only metadata that has separately been approved for publication may be sent.
"""
import json
import secrets
import subprocess
import tempfile
from pathlib import Path

from dataclasses import dataclass
from typing import Callable
from auditor.models.integrity import ValidationError
from auditor.models.integrity import encode, digest, require, HEX, utc
from auditor.models.receipts import MAX_RESULT_BYTES
from auditor.models.journal import initial_state, index_state, verify_transition, claim_batch, close_batch, is_terminal

from auditor.models.infrastructure import JournalConfiguration
FILE = "reservations.json"
PROFILE_FILE = "profile.json"
MAX_STATE_BYTES = 1_000_000

@dataclass(frozen=True)
class JournalChecks:
    identity: Callable
    reserve: Callable
    gate: Callable
    result: Callable
    build_mock: Callable
    mock_pointer: Callable
    activation: Callable | None = None


class GitJournal:
    def __init__(self, *, checks: JournalChecks, configuration: JournalConfiguration):
        require(type(configuration) is JournalConfiguration, "store_configuration")
        self.checks = checks
        self._configuration = configuration
        require(isinstance(configuration.remote, Path) or configuration.read_only
                or configuration.activation_path is not None, "store_execution_contract")
        if configuration.activation_path is not None:
            require(callable(checks.activation), "store_activation_check")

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
                ["git", "-C", str(directory), "-c", "core.hooksPath=/dev/null",
                 "-c", "user.name=Auditor reservation controller",
                 "-c", "user.email=reservation-controller@users.noreply.github.com",
                 *args], input=input_bytes, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, check=False, timeout=self.configuration.git_timeout_seconds)
        except (OSError, subprocess.TimeoutExpired):
            raise ValidationError("git_operation_unknown") from None
        # Never propagate raw git stderr or credential-helper diagnostics.
        require(p.returncode == 0, "git_operation_rejected")
        return p.stdout

    def _validate_result(self,bundle,batch,claim_commit):
        return self.checks.result(bundle,batch,claim_commit)

    def _path(self, name):
        owner = self.configuration.experiment_directory
        return name if owner is None else owner + "/" + name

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
        if self.configuration.experiment_directory is None:
            return {}
        frozen = self._tree_entries(directory, self.genesis)
        journal_path = self._path(FILE).encode()
        require(journal_path in frozen, "store_tree")
        del frozen[journal_path]
        profile = frozen.get(self._path(PROFILE_FILE).encode())
        require(profile == b"100644 blob " + self.configuration.profile_blob.encode(),
                "store_profile_binding")
        owner = self.configuration.experiment_directory.encode() + b"/"
        if self.configuration.infrastructure_sha256 is not None:
            path = self._path("infrastructure.json")
            require(self._managed_blob(frozen, path), "store_infrastructure_binding")
            raw = self._run_git(directory, "show", self.genesis + ":" + path)
            require(0 < len(raw) <= 100_000
                    and digest(raw) == self.configuration.infrastructure_sha256,
                    "store_infrastructure_binding")
            require(self.configuration.activation_path.encode() not in frozen,
                    "store_genesis_state")
        require(not any(path.startswith(owner + b"result-")
                        or path == owner + b"manifest.json" for path in frozen),
                "store_genesis_state")
        return frozen

    def _replace_tree_files(self, directory, head, replacements):
        """Update only designated regular files using an isolated bare Git index."""
        self._run_git(directory, "read-tree", head)
        records = []
        for path, data in replacements.items():
            blob = self._run_git(directory, "hash-object", "-w", "--stdin",
                                 input_bytes=data).decode().strip()
            require(HEX.fullmatch(blob), "store_tree")
            records.append(b"100644 " + blob.encode() + b"\t" + path.encode() + b"\0")
        self._run_git(directory, "update-index", "-z", "--index-info",
                      input_bytes=b"".join(records))
        return self._run_git(directory, "write-tree").decode().strip()

    def _verify_tree_changes(self, directory, previous, following, paths):
        raw = self._run_git(directory, "diff-tree", "--no-commit-id", "--name-only",
                            "--no-renames", "-r", "-t", "-z", previous, following)
        require(not raw or raw.endswith(b"\0"), "store_tree")
        changed = raw.split(b"\0")[:-1]
        # Include tree nodes: an injected empty subtree is not visible in
        # a leaf-only diff. Only ancestors of the exact allowed paths change.
        expected = set()
        for path in paths:
            parts = path.split("/")
            expected.update("/".join(parts[:i]).encode()
                            for i in range(1, len(parts)+1))
        require(len(changed) == len(set(changed))
                and set(changed) == expected, "store_tree_changes")

    def _read_state(self, directory, sha):
        require(isinstance(sha, str) and HEX.fullmatch(sha), "store_head")
        entries = self._tree_entries(directory, sha)
        path = self._path(FILE)
        require(self._managed_blob(entries, path), "store_tree")
        frozen = self._frozen_entries(directory)
        require(all(entries.get(name) == metadata for name, metadata in frozen.items()),
                "store_frozen_tree")
        raw = self._run_git(directory, "show", sha + ":" + path)
        require(len(raw) <= MAX_STATE_BYTES, "store_size")
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValidationError("store_json") from None
        require(raw == encode(value) or raw == encode(value)+b"\n", "store_encoding")
        index_state(value, identity_check=self.checks.identity)
        expected={path.encode(), *frozen}
        if (self.configuration.experiment_directory is None
                and self.configuration.profile_blob is not None):
            require(self._managed_blob(entries, PROFILE_FILE)
                    and self._run_git(directory, "show", sha + ":" + PROFILE_FILE)
                    == encode({"profile_blob": self.configuration.profile_blob}), "store_profile_binding")
            expected.add(PROFILE_FILE.encode())
        for batch in value["batches"]:
            if "result" not in batch:
                continue
            r=batch["result"]
            name=self._path("result-"+r["bundle_sha256"]+".json")
            require(name.encode() not in expected and self._managed_blob(entries, name),
                    "store_result_missing")
            expected.add(name.encode())
            data=self._run_git(directory,"show",sha+":"+name)
            require(len(data)<=MAX_RESULT_BYTES and digest(data)==r["bundle_sha256"],"store_result_digest")
            bundle=json.loads(data)
            require(data==encode(bundle) and self._validate_result(bundle,batch,r["claim_commit"])==r["totals"],
                    "store_result_binding")
            require(all(row["finished_at"] is None or utc(row["finished_at"])<=utc(r["recorded_at"])
                        for row in bundle["ledger"]),"store_result_time")
        activation = self.configuration.activation_path
        if activation is not None and activation.encode() in entries:
            require(self._managed_blob(entries, activation), "store_tree")
            expected.add(activation.encode())
        require(set(entries)==expected,"store_tree")
        return value

    def _activation_entry(self, directory, sha):
        path = self.configuration.activation_path
        if path is None:
            return b""
        return self._run_git(directory, "ls-tree", "-z", sha, "--", path)

    def _verify_history_step(self, directory, previous_sha, previous, sha, candidate):
        require(self._run_git(directory, "rev-list", "--parents", "-n", "1",
                              sha).decode().split() == [sha, previous_sha], "store_history")
        activation = self.configuration.activation_path
        reservation_parent = previous_sha
        if activation is not None:
            before = self._activation_entry(directory, previous_sha)
            after = self._activation_entry(directory, sha)
            batches = previous["batches"]
            if not before and after:
                require(candidate == previous and len(batches) == 1
                        and "claim" not in batches[-1] and not is_terminal(batches[-1])
                        and batches[-1]["revision"] == self.genesis,
                        "store_activation_transition")
                config = self._run_git(directory, "show", sha + ":" + activation)
                message = self.checks.activation(config, previous_sha, batches[-1])
                actual = self._run_git(directory, "show", "-s", "--format=%B", sha)
                require(actual.rstrip(b"\n") == message.encode(), "store_activation_message")
                self._verify_tree_changes(directory, previous_sha, sha, {activation})
                return digest(encode(candidate))
            require(before == after, "store_activation_transition")
            if len(candidate["batches"]) > len(batches):
                require(not batches and not before and previous_sha == self.genesis
                        and candidate["batches"][-1]["revision"] == self.genesis,
                        "store_reservation_revision")
            elif batches and "claim" not in batches[-1] and candidate["batches"] and "claim" in candidate["batches"][-1]:
                claim = candidate["batches"][-1]["claim"]
                require(bool(before) and claim["activation_sha"] == previous_sha,
                        "store_claim_activation")
                reservation_parent = claim["reservation_commit"]
                require(self._run_git(directory, "rev-list", "--parents", "-n", "1",
                                      previous_sha).decode().split()
                        == [previous_sha, reservation_parent], "store_claim_activation")
        state_hash = verify_transition(previous, candidate, previous_commit=reservation_parent,
                                       identity_check=self.checks.identity)
        paths = {self._path(FILE)}
        old_results = {b["result"]["bundle_sha256"] for b in previous["batches"] if "result" in b}
        paths.update(self._path("result-"+b["result"]["bundle_sha256"]+".json")
                     for b in candidate["batches"] if "result" in b
                     and b["result"]["bundle_sha256"] not in old_results)
        self._verify_tree_changes(directory, previous_sha, sha, paths)
        return state_hash

    def _read_head(self, directory):
        out = self._run_git(directory, "ls-remote", "--exit-code", "--refs",
                        self.remote, self.ref).decode().splitlines()
        require(len(out) == 1, "store_ref")
        parts = out[0].split("\t")
        require(len(parts) == 2 and parts[1] == self.ref and HEX.fullmatch(parts[0]), "store_ref")
        return parts[0]

    def _load(self, directory):
        self._run_git(directory, "init", "--bare", "--object-format=sha256")
        self._run_git(directory, "fetch", "--no-tags", "--no-recurse-submodules",
                  self.remote, self.ref)
        head = self._run_git(directory, "rev-parse", "FETCH_HEAD").decode().strip()
        require(HEX.fullmatch(head) and self._read_head(directory) == head, "store_head_changed")
        # The independently pinned genesis is the trust boundary. Its earlier
        # Git ancestry is not journal history; verify every transition after it.
        base = self._read_state(directory, self.genesis)
        require(base == initial_state(), "store_genesis_state")
        history = self._run_git(directory, "rev-list", "--first-parent", "--reverse",
                            self.genesis+".."+head).decode().splitlines()
        current = self.genesis
        state = base
        for sha in history:
            next_state = self._read_state(directory, sha)
            self._verify_history_step(directory, current, state, sha, next_state)
            current, state = sha, next_state
        require(current == head, "store_history")
        return head, state

    def read(self):
        """Fresh protected-ref snapshot with all transitions checked."""
        with tempfile.TemporaryDirectory() as directory:
            return self._load(directory)

    def read_reservation(self,expected, *, activation_sha=None):
        """Read the exact reserved parent even if the owner already claimed this run.
    
        Only the current reservation or its immediate child is admissible;
        all ancestry and state transitions are checked by the protected store.
        The later claim check still binds the actual run and prevents reuse.
        """
        require(isinstance(expected,str) and HEX.fullmatch(expected),"gate_journal_head")
        with tempfile.TemporaryDirectory() as directory:
            head,state=self._load(directory)
            if self.configuration.activation_path is not None:
                require(isinstance(activation_sha, str) and HEX.fullmatch(activation_sha)
                        and activation_sha != expected, "gate_journal_head")
                require(self._run_git(directory, "rev-list", "--parents", "-n", "1",
                                      activation_sha).decode().split() == [activation_sha, expected],
                        "gate_journal_head")
                before = self._read_state(directory, expected)
                if head == activation_sha:
                    require(state == before and bool(self._activation_entry(directory, head))
                            and not self._activation_entry(directory, expected), "gate_journal_head")
                else:
                    require(self._run_git(directory, "rev-list", "--parents", "-n", "1",
                                          head).decode().split() == [head, activation_sha],
                            "gate_journal_head")
                    require(bool(state["batches"]) and "claim" in state["batches"][-1]
                            and not is_terminal(state["batches"][-1])
                            and state["batches"][-1]["claim"]["activation_sha"] == activation_sha
                            and state["batches"][-1]["claim"]["reservation_commit"] == expected,
                            "academic_claim_missing")
                return expected, before
            require(activation_sha is None, "gate_journal_head")
            if head==expected:
                return head,state
            require(self._run_git(directory,"rev-list","--parents","-n","1",head).decode().split()
                    ==[head,expected],"gate_journal_head")
            before=self._read_state(directory,expected)
            require(bool(state["batches"]) and "claim" in state["batches"][-1]
                    and "result" not in state["batches"][-1]
                    and "closure" not in state["batches"][-1],"academic_claim_missing")
            return expected,before

    def activate(self, config, *, expected_head, publication_approved=False):
        """Publish the one activation commit, never a claim or execution grant."""
        require(not self.read_only and self.configuration.activation_path is not None,
                "store_activation_configuration")
        require(publication_approved is True, "publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            require(len(previous["batches"]) == 1
                    and "claim" not in previous["batches"][-1]
                    and not is_terminal(previous["batches"][-1])
                    and not self._activation_entry(directory, head), "store_activation_transition")
            message = self.checks.activation(config, head, previous["batches"][-1])
            sha, state_hash = self._publish(directory, head, previous, previous, message,
                                            activation_config=config)
            return {"activation_sha": sha, "reservation_commit": head, "state_sha256": state_hash}

    def _publish_transition(self, *, expected_head, publication_approved, build, message):
        """Atomically publish a caller-validated domain transition and verify readback.

        This is a persistence operation, not an authorization grant. The application
        callback must verify execution authority before constructing a candidate.
        """
        require(not self.read_only, "store_probe_read_only")
        require(publication_approved is True, "publication_approval")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            candidate, bundle, result = build(head, previous)
            sha, state_hash = self._publish(directory, head, previous, candidate, message,
                                            bundle=bundle)
            return result, sha, state_hash

    def reserve(self, approved_plan, prepared, *, expected_head,
                publication_approved=False):
        """Persist exactly one reservation before handing off to a runner.

        Returns only after remote readback. On any failure or ambiguous
        outcome, stop; inspect existing history rather than retrying.
        This low-level rehearsal operation is local-only. Remote reservations
        must use OwnerService's reviewed approval transition.
        """
        require(not self.read_only, "store_probe_read_only")
        require(isinstance(self.configuration.remote, Path) and self.configuration.remote.is_dir(),
                "store_reservation_local_only")
        require(publication_approved is True, "publication_approval")
        require(isinstance(expected_head, str) and HEX.fullmatch(expected_head),
                "store_expected_head")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            candidate = self.checks.reserve(previous, approved_plan, prepared)
            sha, state_hash = self._publish(directory, head, previous, candidate,
                                            "Append reserved auditor batch")
            return {"reservation_commit": sha, "previous_commit": head,
                    "state_sha256": state_hash,
                    "plan_sha256": candidate["batches"][-1]["plan_sha256"]}

    def claim(self, *, plan, prepared, reservation_commit, activation_sha, event,
              publication_approved=False):
        """Consume one synthetic reservation before returning a fresh claim.

        This controller-side path has no API transport. An ambiguous write
        or a lost response burns the claim; never recover it for execution.
        This operation is local-only; remote claims require the observed
        workflow transition in OwnerService.
        """
        require(not self.read_only, "store_probe_read_only")
        require(isinstance(self.configuration.remote, Path) and self.configuration.remote.is_dir(),
                "store_claim_local_only")
        require(publication_approved is True, "publication_approval")
        require(isinstance(reservation_commit, str) and HEX.fullmatch(reservation_commit),
                "store_expected_head")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == reservation_commit, "store_stale_head")
            binding = self.checks.gate(plan, prepared, (head, previous), reservation_commit,
                                    activation_sha, event)
            nonce = secrets.token_hex(32)
            candidate = claim_batch(previous, binding=binding, nonce=nonce, identity_check=self.checks.identity)
            sha, state_hash = self._publish(directory, head, previous, candidate,
                                            "Consume auditor execution claim")
            return {**binding, "claim_commit": sha, "claim_nonce": nonce,
                    "state_sha256": state_hash}

    def close(self, *, expected_head, reason, publication_approved=False):
        """Explicit abandonment; never release budget or permit a replay."""
        require(not self.read_only, "store_probe_read_only")
        require(publication_approved is True, "publication_approval")
        require(isinstance(expected_head, str) and HEX.fullmatch(expected_head),
                "store_expected_head")
        with tempfile.TemporaryDirectory() as directory:
            head, previous = self._load(directory)
            require(head == expected_head, "store_stale_head")
            candidate = close_batch(previous, reason=reason, identity_check=self.checks.identity)
            sha, state_hash = self._publish(directory, head, previous, candidate,
                                            "Close abandoned auditor batch")
            return {"closure_commit": sha, "state_sha256": state_hash}

    def finalize_mock(self, result, *, expected_head):
        """Persist normalized mock data and receipt in one local Git commit.

        Only local fixture remotes are allowed. No publishing of real or
        academic results; a recovered receipt cannot authorize execution.
        """
        require(not self.read_only and Path(self.remote).is_absolute()
                and Path(self.remote).is_dir(),"result_local_only")
        require(isinstance(expected_head,str) and HEX.fullmatch(expected_head),
                "store_expected_head")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self._load(directory)
            require(head==expected_head,"store_stale_head")
            require(bool(previous["batches"]),"result_claim")
            batch=previous["batches"][-1]
            require("claim" in batch and not is_terminal(batch),"result_already_finalized")
            bundle=self.checks.build_mock(result,batch,head)
            pointer=self.checks.mock_pointer(bundle,batch,head)
            candidate=json.loads(encode(previous))
            candidate["batches"][-1]["result"]=pointer
            sha,state_hash=self._publish(directory,head,previous,candidate,
                                         "Finalize synthetic result",bundle=bundle)
            return {"result_commit":sha,"state_sha256":state_hash,**pointer}

    def read_result(self, bundle_sha256):
        require(isinstance(bundle_sha256,str) and HEX.fullmatch(bundle_sha256),"result_digest")
        with tempfile.TemporaryDirectory() as directory:
            head,state=self._load(directory)
            require(any(b.get("result",{}).get("bundle_sha256")==bundle_sha256
                        for b in state["batches"]),"store_result_missing")
            return json.loads(self._run_git(directory,"show",head+":"+self._path("result-"+bundle_sha256+".json")))

    def _publish(self, directory, head, previous, candidate, message, *, bundle=None,
                 activation_config=None):
        require(not self.read_only, "store_probe_read_only")
        if activation_config is not None:
            require(self.configuration.activation_path is not None and bundle is None,
                    "store_activation_configuration")
            replacements = {self.configuration.activation_path: activation_config}
        else:
            raw = encode(candidate)
            require(len(raw) <= MAX_STATE_BYTES, "store_size")
            replacements = {self._path(FILE): raw}
            if bundle is not None:
                data=encode(bundle)
                replacements[self._path("result-"+digest(data)+".json")] = data
        tree = self._replace_tree_files(directory, head, replacements)
        sha = self._run_git(directory, "commit-tree", tree, "-p", head,
                        "-m", message).decode().strip()
        # The commit has exactly one parent, the reviewed expected head.
        # Lease rejects a changed or deleted ref, including rollback.
        # No unconditional force push or alternate ref is permitted.
        require(self._run_git(directory,"rev-list","--parents","-n","1",sha).decode().split()
                == [sha, head], "store_history")
        # Validate the complete candidate tree and its receipts locally before
        # publishing. A post-push check alone cannot undo an invalid commit.
        require(self._read_state(directory, sha) == candidate, "store_candidate_state")
        state_hash = self._verify_history_step(directory, head, previous, sha, candidate)
        self._run_git(directory, "push", "--force-with-lease="+self.ref+":"+head,
                  self.remote, sha+":"+self.ref)
        require(self._read_head(directory) == sha, "store_readback_changed")
        require(self._read_state(directory, sha) == candidate, "store_readback_state")
        return sha, state_hash
