"""Verify exact source descriptions for a small review batch and encrypt evidence.

Only ciphertext and aggregate counts are exported by CI. The reviewer owns the
private key. This uses the same public, pinned data as the framework import.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from learning_commons_frameworks import stream, URL, NODES_SHA, rights
from wa_reconcile import read_verified

TASKS_SHA = "c1b1c2f08822006b57bcb59502862e0d3a47d8458022c9f3e02b015b2cb97902"
BATCH_SIZE = 16
AAD = b"yggdrasil-wa-va-evidence-v1"


def select(tasks):
    wanted = {}
    for task in tasks:
        for side in ("washington","virginia"):
            item = task[side]
            for node in [item["node"]] + [n for level in item["ancestors_by_distance"] for n in level]:
                if not node["description_sha256"]:
                    continue
                ident = node["id"]
                if ident in wanted and wanted[ident] != node:
                    raise ValueError("Conflicting evidence descriptors")
                wanted[ident] = node
    return wanted


def verify_node(node, expected):
    p = node["properties"]
    text = str(p.get("description") or "").strip()
    if not rights(p) or p.get("license") != expected["license"]:
        raise ValueError("Item rights metadata mismatch")
    if p.get("attributionStatement") != expected["attribution"]:
        raise ValueError("Attribution mismatch")
    if hashlib.sha256(text.encode()).hexdigest() != expected["description_sha256"]:
        raise ValueError("Description hash mismatch")
    if str(p.get("caseIdentifierUUID") or "") != expected["case_uuid"]:
        raise ValueError("CASE UUID mismatch")
    return {"descriptor":expected,"description":text,
            "normalization":"trimmed outer whitespace only"}


def encrypt(payload, public_key):
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    wrapped = public_key.encrypt(key,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                  algorithm=hashes.SHA256(),label=None))
    return wrapped,nonce+AESGCM(key).encrypt(nonce,payload,AAD)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("tasks","public-key","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--offset",type=int,default=0)
    a=parser.parse_args()
    if a.offset < 0 or a.offset % BATCH_SIZE:
        raise ValueError("Offset must be a nonnegative batch boundary")
    tasks=read_verified(a.tasks,TASKS_SHA)[a.offset:a.offset+BATCH_SIZE]
    if len(tasks)!=BATCH_SIZE:
        raise ValueError("Unexpected review batch")
    wanted=select(tasks)
    descriptions={}
    def consume(node):
        ident=node["identifier"]
        if ident in wanted:
            if ident in descriptions:
                raise ValueError("Duplicate source evidence")
            descriptions[ident]=verify_node(node,wanted[ident])
    source=stream(URL,consume,512*1024*1024,NODES_SHA)
    if set(descriptions)!=set(wanted):
        raise ValueError("Missing evidence")
    payload=json.dumps({"tasks":tasks,"descriptions":descriptions,"source":source},
                       ensure_ascii=False,sort_keys=True).encode()
    pub=serialization.load_pem_public_key(a.public_key.read_bytes())
    wrapped,ciphertext=encrypt(payload,pub)
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"wrapped_key.bin").write_bytes(wrapped)
    (a.output/"evidence.enc").write_bytes(ciphertext)
    report={"batch_offset":a.offset,"verified_tasks":len(tasks),"verified_descriptions":len(descriptions),
            "source_sha256":source["sha256"],"tasks_sha256":TASKS_SHA,
            "encrypted_evidence_sha256":hashlib.sha256(ciphertext).hexdigest(),
            "public_key_sha256":hashlib.sha256(a.public_key.read_bytes()).hexdigest(),
            "plaintext_exported":False,"accepted_labels":0}
    (a.output/"summary.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
