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


class GitJournal:
    def __init__(self, *, checks: JournalChecks, configuration: JournalConfiguration):
        require(type(configuration) is JournalConfiguration, "store_configuration")
        self.checks = checks
        self._configuration = configuration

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

    def _read_state(self, directory, sha):
        require(isinstance(sha, str) and HEX.fullmatch(sha), "store_head")
        tree = self._run_git(directory, "ls-tree", "-r", sha).decode().splitlines()
        require(all(line.startswith("100644 blob ") and "\t" in line for line in tree), "store_tree")
        files={line.split("\t",1)[1] for line in tree}
        require(FILE in files and len(files)==len(tree),"store_tree")
        raw = self._run_git(directory, "show", sha + ":" + FILE)
        require(len(raw) <= MAX_STATE_BYTES, "store_size")
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            raise ValidationError("store_json") from None
        require(raw == encode(value) or raw == encode(value)+b"\n", "store_encoding")
        index_state(value, identity_check=self.checks.identity)
        expected={FILE}
        if self.configuration.profile_blob is not None:
            require(PROFILE_FILE in files and self._run_git(directory, "show", sha + ":" + PROFILE_FILE)
                    == encode({"profile_blob": self.configuration.profile_blob}), "store_profile_binding")
            expected.add(PROFILE_FILE)
        for batch in value["batches"]:
            if "result" not in batch:
                continue
            r=batch["result"]
            name="result-"+r["bundle_sha256"]+".json"
            require(name not in expected and name in files,"store_result_missing")
            expected.add(name)
            data=self._run_git(directory,"show",sha+":"+name)
            require(len(data)<=MAX_RESULT_BYTES and digest(data)==r["bundle_sha256"],"store_result_digest")
            bundle=json.loads(data)
            require(data==encode(bundle) and self._validate_result(bundle,batch,r["claim_commit"])==r["totals"],
                    "store_result_binding")
            require(all(row["finished_at"] is None or utc(row["finished_at"])<=utc(r["recorded_at"])
                        for row in bundle["ledger"]),"store_result_time")
        require(files==expected,"store_tree")
        return value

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
        if self.configuration.profile_blob is not None:
            require(self._run_git(directory, "rev-list", "--parents", "-n", "1", self.genesis).decode().split()
                    == [self.genesis], "store_profile_genesis")
        base = self._read_state(directory, self.genesis)
        require(base == initial_state(), "store_genesis_state")
        history = self._run_git(directory, "rev-list", "--first-parent", "--reverse",
                            self.genesis+".."+head).decode().splitlines()
        current = self.genesis
        state = base
        for sha in history:
            lineage = self._run_git(directory, "rev-list", "--parents", "-n", "1", sha).decode().split()
            require(lineage == [sha, current], "store_history")
            next_state = self._read_state(directory, sha)
            verify_transition(state, next_state, previous_commit=current, identity_check=self.checks.identity)
            current, state = sha, next_state
        require(current == head, "store_history")
        return head, state

    def read(self):
        """Fresh protected-ref snapshot with all transitions checked."""
        with tempfile.TemporaryDirectory() as directory:
            return self._load(directory)

    def read_reservation(self,expected):
        """Read the exact reserved parent even if the owner already claimed this run.
    
        Only the current reservation or its immediate child is admissible;
        all ancestry and state transitions are checked by the protected store.
        The later claim check still binds the actual run and prevents reuse.
        """
        require(isinstance(expected,str) and HEX.fullmatch(expected),"gate_journal_head")
        with tempfile.TemporaryDirectory() as directory:
            head,state=self._load(directory)
            if head==expected:
                return head,state
            require(self._run_git(directory,"rev-list","--parents","-n","1",head).decode().split()
                    ==[head,expected],"gate_journal_head")
            before=self._read_state(directory,expected)
            require(bool(state["batches"]) and "claim" in state["batches"][-1]
                    and "result" not in state["batches"][-1]
                    and "closure" not in state["batches"][-1],"academic_claim_missing")
            return expected,before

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
            return json.loads(self._run_git(directory,"show",head+":result-"+bundle_sha256+".json"))

    def _publish(self, directory, head, previous, candidate, message, *, bundle=None):
        require(not self.read_only, "store_probe_read_only")
        state_hash = verify_transition(previous, candidate, previous_commit=head, identity_check=self.checks.identity)
        raw = encode(candidate)
        require(len(raw) <= MAX_STATE_BYTES, "store_size")
        blob = self._run_git(directory, "hash-object", "-w", "--stdin",
                         input_bytes=raw).decode().strip()
        entries=[line for line in self._run_git(directory,"ls-tree",head).decode().splitlines()
                 if not line.endswith("\t"+FILE)]
        entries.append("100644 blob "+blob+"\t"+FILE)
        if bundle is not None:
            data=encode(bundle)
            result_blob=self._run_git(directory,"hash-object","-w","--stdin",input_bytes=data).decode().strip()
            entries.append("100644 blob "+result_blob+"\tresult-"+digest(data)+".json")
        tree=self._run_git(directory,"mktree",input_bytes=("\n".join(entries)+"\n").encode()).decode().strip()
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
        self._run_git(directory, "push", "--force-with-lease="+self.ref+":"+head,
                  self.remote, sha+":"+self.ref)
        require(self._read_head(directory) == sha, "store_readback_changed")
        require(self._read_state(directory, sha) == candidate, "store_readback_state")
        return sha, state_hash
