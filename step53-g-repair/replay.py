"""Revalidate the archived G batches, leaving all input paths read-only."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys
import tempfile

from collector import collect, compare_closed, require

def rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))

def match(row, result):
    count=0
    for key, actual in result.items():
        value=row.get(key)
        if value in ("", None):
            continue
        expected=type(actual)(value) if isinstance(actual,(float,int)) else value
        require(actual==expected, f"{row['raw_path']} {key}: old={expected!r} new={actual!r}")
        count+=1
    return count

def run(args):
    g,out=args.root,args.out
    out.mkdir(exist_ok=False,parents=True)
    perf=rows(args.tables/"PERFORMANCE.csv")
    correctness={r["raw_path"]:r for r in rows(args.tables/"CORRECTNESS.csv")}
    supply=rows(args.tables/"SUPPLY_TRIALS.csv")
    session=g/"raw/p3-g-open-01"
    selected=[r for r in perf if not args.sample or (r["method"]=="erc721.ownerOf" and r["phase"]=="smoke")]
    if not args.sample:
        selected+=supply
    with (out/"checks.jsonl").open("x") as log:
        statuses=Counter()
        for i,r in enumerate(selected):
            case=Path(r["raw_path"])
            info={k:r.get(k,"") for k in ("method","phase","trial","batch","group","raw_path")}
            try:
                case.resolve().relative_to((g/"raw").resolve())
                ref=None
                historical_fail=r["status"]=="FAILED"
                if r.get("trial"):
                    ref=session/r["method"]/"control-reference/receipts.jsonl"
                    count=int(r["rate"])*int(r["seconds"])
                else:
                    count=10 if r["phase"]=="smoke" else 100
                saved=case/"receipts.jsonl"
                with tempfile.TemporaryDirectory(dir=out) as temp:
                    got=collect(case/"raw.log",Path(temp)/"audit.sqlite",r["group"],r["method"].split("@")[0],count,
                                archived=saved,reference=ref,partial_archive=historical_fail)
                info.update(got)
                if not historical_fail:
                    info["old_performance_fields_identical"]=match(r,got)
                    info["old_correctness_fields_identical"]=match(correctness[str(case)],got)
                    if (case/"lifecycle.json").is_file():
                        info["old_lifecycle_fields_identical"]=match(
                            dict(json.loads((case/"lifecycle.json").read_text()),raw_path=str(case)),got)
                    if (case/"inventory-audit.json").is_file():
                        require(got["inventory"]==json.loads((case/"inventory-audit.json").read_text()),
                                "inventory summary differs")
                    if r.get("trial"):
                        require(int(correctness[str(case)]["open_compared"])==got["parity_compared"],"old open parity count")
                    else:
                        companion=case.parent/"G0/receipts.jsonl"
                        info["parity_compared"]=compare_closed(companion,saved)
                        old=correctness[str(case)]
                        require(int(old["compared"])==info["parity_compared"] and json.loads(old["different_txids"])==[],
                                "old closed parity count")
                info.update(status="VERIFIED",historical_status=r["status"])
            except Exception as exc:
                info.update(status="FAILED",error=str(exc))
            statuses[info["status"]]+=1
            log.write(json.dumps(info)+"\n")
            log.flush()
            if info["status"]=="FAILED" or r.get("trial")=="hold" or (i+1)%20==0:
                print(i+1,info["status"],r["method"],r["group"],r.get("trial",""),info.get("error",""),flush=True)
    print(statuses)
    return int(statuses["FAILED"]>0)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("tables",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--sample",action="store_true")
    sys.exit(run(p.parse_args()))
