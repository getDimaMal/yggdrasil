"""Atomic academic receipt publication rehearsal, never production evidence.

The production GitReservationStore still rejects academic offline bundles.
This explicit local-only subclass shares Git CAS/history verification, and
validates the entire frozen attempt set without reconstructing source text.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from copy import deepcopy

from auditor.tests.support.experiment import validate_frozen_offline_bundle
from auditor.tests.support.academic_results import validate_rehearsal
from auditor.tests.support.transport import rehearse_transport
from auditor.models.contracts import ValidationError
from auditor.models.integrity import digest, encode
from auditor.storages.store import GitReservationStore
from auditor.models.context import StoreConfiguration
from auditor.tests.support.deployment import REF
from auditor.tests.support.experiment import PILOT_STORE_CHECKS
from auditor.models.integrity import HEX, require, utc
from auditor.models.receipts import BINDING, result_envelope

class AcademicFixtureStore(GitReservationStore):
    def __init__(self, *, remote, genesis):
        require(isinstance(remote,Path) and remote.is_absolute() and remote.is_dir(),
                "academic_publication_local_only")
        super().__init__(checks=PILOT_STORE_CHECKS,
            configuration=StoreConfiguration(remote,REF,genesis))

    def _validate_result(self,bundle,batch,claim_commit):
        require(Path(self.remote).is_absolute() and Path(self.remote).is_dir(),
                "academic_publication_local_only")
        return validate_frozen_offline_bundle(bundle,batch,claim_commit)

    def finalize_rehearsal(self,result,plan,prepared,*,expected_head):
        require(Path(self.remote).is_absolute() and Path(self.remote).is_dir()
                and not self.read_only,"academic_publication_local_only")
        require(isinstance(expected_head,str) and HEX.fullmatch(expected_head),
                "store_expected_head")
        with tempfile.TemporaryDirectory() as directory:
            head,previous=self._load(directory)
            require(head==expected_head,"store_stale_head")
            require(bool(previous["batches"]),"result_claim")
            batch=previous["batches"][-1]
            require("claim" in batch and "result" not in batch,"result_already_finalized")
            bundle=json.loads(encode(result_envelope(result)))
            totals=validate_rehearsal(bundle,plan,prepared,batch,head)
            require(self._validate_result(bundle,batch,head)==totals,"academic_result_metadata")
            now=datetime.now(timezone.utc)
            require(now>=utc(batch["claim"]["claimed_at"])
                and all(row["finished_at"] is None or utc(row["finished_at"])<=now
                        for row in bundle["ledger"]),"result_time")
            pointer={"claim_commit":head,"bundle_sha256":digest(encode(bundle)),
                     "recorded_at":now.isoformat(),"totals":totals}
            candidate=json.loads(encode(previous))
            candidate["batches"][-1]["result"]=pointer
            sha,state_hash=self._publish(directory,head,previous,candidate,
                "Finalize OFFLINE academic fixture only",bundle=bundle)
            return {"result_commit":sha,"state_sha256":state_hash,**pointer}

def verify_atomic_publication(store,plan,prepared,claim,root):
    require(type(store) is GitReservationStore and Path(store.remote).is_absolute()
            and Path(store.remote).is_dir(),"academic_publication_local_only")
    root=Path(root)
    head,state=store.read()
    binding={k:claim[k] for k in BINDING}
    require(head==binding["claim_commit"] and claim["execution_authorized"] is False,
            "academic_fixture_claim")
    result,stats=rehearse_transport(plan,prepared,binding,root/"atomic.sqlite3")
    fixture=AcademicFixtureStore(remote=Path(store.remote),genesis=store.genesis)
    altered=deepcopy(result)
    altered["records"][0]["identity"]["request_sha256"]="0"*64
    try:
        fixture.finalize_rehearsal(altered,plan,prepared,expected_head=head)
    except ValidationError:
        require(fixture.read()==(head,state),"academic_invalid_result_mutation")
    else:
        raise ValidationError("academic_invalid_result_accepted")
    receipt=fixture.finalize_rehearsal(result,plan,prepared,expected_head=head)
    reopened=AcademicFixtureStore(remote=Path(store.remote),genesis=store.genesis)
    new,after=reopened.read()
    require(new==receipt["result_commit"] and digest(encode(after))==receipt["state_sha256"],
            "academic_atomic_readback")
    persisted=reopened.read_result(receipt["bundle_sha256"])
    require(persisted==result_envelope(result)
            and receipt["totals"]["provisional"]==stats["fixture_calls"]==8,
            "academic_atomic_readback")
    try:
        reopened.finalize_rehearsal(result,plan,prepared,expected_head=head)
    except ValidationError as exc:
        require(str(exc)=="store_stale_head","academic_publication_replay")
    else:
        raise ValidationError("academic_publication_replay")
    require(reopened.read()==(new,after),"academic_replay_mutation")
    # Ordinary store must reject this journal rather than treating fake
    # academic decisions as provider evidence, even on the same local remote.
    try:
        store.read()
    except ValidationError as exc:
        require(str(exc)=="result_mock_only","academic_fixture_isolation")
    else:
        raise ValidationError("academic_fixture_isolation")
    return {"mode":"isolated_atomic_academic_publication","attempts":8,
        "fixture_calls":8,"atomic_pointer_and_bundle":True,"fresh_reader_verified":True,
        "tampered_result_rejected":True,"publication_replay_rejected":True,
        "ordinary_store_rejected_fixture":True,"provider_calls":0,
        "production_journal_writes":0,"canonical_changes":0,"execution_authorized":False}
