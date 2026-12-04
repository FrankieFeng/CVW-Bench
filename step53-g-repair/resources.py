"""Sample service cgroups and process footprints using their actual memberships."""
import csv
import json
import os
from pathlib import Path
import time

CG = Path("/sys/fs/cgroup")
LIMITS = {"memory.max": "3221225472", "memory.swap.max": "0", "pids.max": "600"}
STAT = ("anon","file","kernel","slab","slab_reclaimable","slab_unreclaimable","sock","file_dirty","file_writeback")
FILES = (*LIMITS,"memory.current","memory.peak","memory.stat","memory.events","memory.pressure",
         "pids.current","pids.events","cpu.stat")

def read(path):
    return path.read_text().strip()

def membership(pid):
    line, = (line for line in read(Path(f"/proc/{pid}/cgroup")).splitlines() if line.startswith("0::"))
    return line[3:]

def snap(group):
    base=CG/group.lstrip("/")
    return {key:read(base/key) for key in FILES}

def ancestors(group):
    path=CG/group.lstrip("/")
    result={}
    while path.is_relative_to(CG):
        result[str(path)]={key:read(path/key) for key in LIMITS if (path/key).is_file()}
        if path==CG:
            return result
        path=path.parent

def verify_limits(stats):
    actual={key:stats[key] for key in LIMITS}
    if actual!=LIMITS or os.sched_getaffinity(0)!=set(range(16)):
        raise ValueError(f"unexpected cgroup limits/affinity {actual} {os.sched_getaffinity(0)}")

def kv(raw):
    return {parts[0]:parts[1] for line in raw.splitlines() if len(parts:=line.split(maxsplit=1))==2}

def resource_events(stats):
    counters=kv(stats["memory.events"])
    return any(int(counters[k]) for k in ("max","oom","oom_kill")) or int(kv(stats["pids.events"])["max"])

def process(pid):
    ptr=Path(f"/proc/{pid}")
    try:
        status=kv(read(ptr/"status"))
        smaps=kv(read(ptr/"smaps_rollup"))
        return {
            "pid":pid,"rss_kib":int(status["VmRSS:"].split()[0]),"pss_kib":int(smaps["Pss:"].split()[0]),
            "rss_peak_kib":int(status["VmHWM:"].split()[0]),
            "threads":int(status["Threads:"]),"fd":sum(1 for _ in (ptr/"fd").iterdir()),
        }
    except (OSError,KeyError,ProcessLookupError):
        return {"pid":pid,"process_sample":"unavailable (exit or access race)"}

def log_csv(path, samples):
    out=[]
    for row in samples:
        flat={k:v for k,v in row.items() if k not in ("cgroup","process")}
        flat.update(row["process"])
        cg=row["cgroup"]
        for key in ("memory.current","memory.peak","memory.max","memory.swap.max","pids.current","pids.max"):
            flat[key]=cg.get(key,"")
        for group,keys in (("memory.stat",STAT),("memory.events",("max","oom","oom_kill")),
                           ("cpu.stat",("usage_usec","user_usec","system_usec")),("pids.events",("max",))):
            vals=kv(cg.get(group,""))
            flat.update({f"{group}.{key}":vals.get(key,"") for key in keys})
        flat["memory.pressure"]=cg.get("memory.pressure","").replace("\n"," | ")
        out.append(flat)
    fields=list(dict.fromkeys(k for row in out for k in row))
    with path.open("x",newline="") as stream:
        writer=csv.DictWriter(stream,fields)
        writer.writeheader()
        writer.writerows(out)

def monotonic_sample(role,pid,group,stage):
    try:
        cg=snap(group)
    except FileNotFoundError:
        cg={}
    return dict(monotonic_ns=time.monotonic_ns(),role=role,stage=stage,group=group,
                cgroup=cg,process=process(pid))

def write(path, row):
    with path.open("x") as f:
        json.dump(row,f,indent=2)
        f.write("\n")
