"""One-time Groq smoke test; only locally authored synthetic examples.

The fixtures are hardcoded, not loaded from any educational dataset.
No API call in default mode. Stop on first error; no retries or paid fallback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from ai_analytical_auditor import encode, validate
from llm_providers import GroqProvider, ProviderError, GROQ_MAX_OUTPUT

VERSION = "groq-synthetic-v1"
MAX_CALLS = 2
MAX_BATCH_REQUEST_BUDGET = 8000  # bytes + output token limits: conservative heuristic

FIXTURES = (
    ("synthetic-equivalent",
     "Compute the perimeter of a rectangle given its length and width.",
     "Determine a rectangle's perimeter from its two side dimensions.",
     "equivalent"),
    ("synthetic-unrelated",
     "Calculate the median of an ordered set of numbers.",
     "Identify whether two lines in a plane are perpendicular.",
     "unrelated"),
)


def fixtures():
    for ident, a, b, expected in FIXTURES:
        def side(suffix, text):
            return {"requirement": {"id": ident+suffix, "code": "SYNTHETIC",
                "grades": "6", "description": text}, "ancestors_by_distance":[]}
        yield ident, {"washington":side("-a",a),"virginia":side("-b",b)}, expected


def write(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+"\n", encoding="utf-8")


def run(output, live=False, key="", provider=None):
    provider = provider or GroqProvider()
    prepared = [(ident,payload,expected,provider.prepare(payload))
                for ident,payload,expected in fixtures()]
    if len(prepared)>MAX_CALLS:
        raise ProviderError("request_count_limit")
    budget = sum(len(encode(body))+GROQ_MAX_OUTPUT for *_,body in prepared)
    if budget>MAX_BATCH_REQUEST_BUDGET:
        raise ProviderError("batch_budget_limit")
    output.mkdir(parents=True,exist_ok=True)
    summary={"protocol":VERSION,"mode":"live" if live else "dry_run",
             "provider":provider.name,"model":provider.model,
             "synthetic_only":True,"real_source_sent":False,
             "planned":len(prepared),"attempted":0,"validated":0,
             "expected_relation_matches":0,"input_tokens":0,"output_tokens":0,
             "accepted_labels":0,"main_graph_modified":False,
             "max_calls":MAX_CALLS,"batch_budget_heuristic":budget,
             "status":"prepared"}
    write(output/"plan.json",{
        "protocol":VERSION,"requests":[{"task_id":ident,
            "request_sha256":hashlib.sha256(encode(body)).hexdigest(),
            "request_bytes":len(encode(body))} for ident,_,_,body in prepared]})
    if not live:
        write(output/"summary.json",summary)
        return summary
    if not key:
        summary["status"]="missing_key"
        write(output/"summary.json",summary)
        raise ProviderError("missing_key")
    results=[]
    for ident,payload,expected,body in prepared:
        summary["attempted"]+=1
        try:
            decision,meta=provider.complete(body,key)
            validate(decision,payload)
        except Exception as exc:
            summary["status"]=str(exc) if isinstance(exc,ProviderError) else "validation_failed"
            write(output/"summary.json",summary)
            raise ProviderError("smoke_stopped_"+summary["status"]) from None
        summary["validated"]+=1
        summary["expected_relation_matches"]+=int(decision["relation"]==expected)
        summary["input_tokens"]+=meta["input_tokens"]
        summary["output_tokens"]+=meta["output_tokens"]
        results.append({"task_id":ident,"expected_relation":expected,
                        "decision":decision,"api":meta,
                        "request_sha256":hashlib.sha256(encode(body)).hexdigest()})
        write(output/"decisions.json",results)
        write(output/"summary.json",summary)
    summary["status"]="completed"
    write(output/"summary.json",summary)
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    try:
        report=run(args.output,args.live,os.environ.get("GROQ_API_KEY","") if args.live else "")
    except ProviderError as exc:
        print("Smoke test stopped:",str(exc))
        raise SystemExit(1) from None
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
