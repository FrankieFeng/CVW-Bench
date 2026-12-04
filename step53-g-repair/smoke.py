"""Run only frozen ten-transaction smoke fixtures on P3 in separate units."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import threading
import traceback
import time
import uuid

from collector import collect, compare_closed, require
from resources import ancestors, log_csv, membership, monotonic_sample, resource_events, snap, verify_limits, write

HERE=Path(__file__).resolve().parent
RESOURCE_ARGS=["-p","MemoryMax=3G","-p","MemorySwapMax=0","-p","TasksMax=600",
               "-p","CPUAffinity=0-15","-p","OOMPolicy=kill"]

def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def read(path):
    return json.loads(path.read_text())

def smoke(g, out, method, group, opened):
    key=f"{method}-{group}-{'open' if opened else 'closed'}"
    case=out/key
    case.mkdir()
    old=(g/"raw/p3-g-open-01"/method/group/"preview" if opened else
         g/"raw/p3-g-short-final/smoke/0"/method/group)
    identity=read(old/"identity.json")
    elf=g/"build"/f"{group}.test"
    native=Path(identity["env"]["LD_LIBRARY_PATH"])/"libwasmer.so"
    require(sha(elf)==identity["elf_sha"] and sha(native)==identity["native_sha"],"frozen ELF/Native SHA")
    manifest=read(old/"guest_manifest.json")
    for guest in manifest["Artifacts"]:
        guest["Path"]=str(Path(guest["Path"]).resolve())
        require(sha(guest["Path"])==guest["SHA256"]==identity["guest_sha"],"frozen Guest SHA")
    write(case/"guest.json",manifest)
    adapter=native.parent.parent/"adapters/run_series.py"
    require(sha(adapter)==identity["adapter_sha"] and sha(adapter.with_name("fixture.py"))==identity["fixture_sha"],
            "frozen adapter/fixture identities")
    os.environ["STEP51_VARIANT"]="F4"
    sys.path.insert(0,str(adapter.parent))
    spec=importlib.util.spec_from_file_location("frozen_adapter",adapter)
    a=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(a)
    fixture=old/"fixture.json"
    base_env={k:a.ENV[k] for k in ("TZ","GODEBUG","GOTRACEBACK","CM_WASMER_FORCE_NO_REUSE",
              "CHAINMAKER_WASMER_PROCESS_ISOLATION","CM_CVW_COPY","CM_CVW_COW","CM_CVW_STEP51_PROPOSER_REUSE")}
    env=base_env | identity["env"] | dict(BENCH_VM_ROLE="proposer",BENCH_FIXTURE=str(fixture),
              BENCH_MANIFEST=str(case/"guest.json"),BENCH_OUTPUT=str(case/"receipts"),STEP41="1")
    require((env["STEP53_G_RATE"],env["STEP53_G_SECONDS"])==(("5","2") if opened else ("0","0")),
            "smoke workload guard")
    plan=dict(argv=[str(elf),"-test.run=^TestVMOnlyBenchmark$","-test.v","-test.timeout=110s"],env=env)
    write(case/"launch.json",plan)
    write(case/"identity.json",identity | {"fixture_json_sha":sha(fixture)})
    unit=f"step53-g-repair-vm-{uuid.uuid4().hex[:10]}.service"
    exit_helper=f"{sys.executable} -B {HERE/'vm_exec.py'} exit {case}"
    cmd=["systemd-run","--user","--quiet","--wait","--pipe",f"--unit={unit}",*RESOURCE_ARGS,
         "-p","RuntimeMaxSec=140","-p",f"ExecStopPost={exit_helper}",
         sys.executable,"-B",str(HERE/"vm_exec.py"),"run",str(case)]
    write(case/"supervisor.json",cmd)
    collector_group=membership(os.getpid())
    before=snap(collector_group)
    verify_limits(before)
    write(case/"collector-start.json",dict(pid=os.getpid(),group=collector_group,
          cgroup=before,ancestors=ancestors(collector_group)))
    stage=["capture"]
    errors=[]
    native_seen=[]
    done=threading.Event()
    def monitor():
        vm=None
        tick=0
        vm_sampled=False
        with (case/"resources.jsonl").open("x") as f:
            while not done.is_set():
                if not vm and (case/"vm-start.json").is_file():
                    try:
                        vm=read(case/"vm-start.json")
                        require(vm["group"]!=collector_group, "VM and collector unexpectedly share cgroup")
                    except json.JSONDecodeError:
                        vm=None
                groups=[collector_group]
                if vm:
                    groups.append(vm["group"])
                rows=[]
                if tick%10==0:
                    rows.append(monotonic_sample("collector",os.getpid(),collector_group,stage[0]))
                if vm:
                    if tick%10==0 or not vm_sampled:
                        w=monotonic_sample("vm",vm["pid"],vm["group"],stage[0])
                        if w["cgroup"] and "pss_kib" in w["process"]:
                            rows.append(w)
                            vm_sampled=True
                    ptr=Path(f"/proc/{vm['pid']}")
                    try:
                        paths={s.split(maxsplit=5)[-1] for s in (ptr/"maps").read_text().splitlines()
                               if "libwasmer.so" in s}
                        if paths and paths!={str(native.resolve())}:
                            errors.append(f"unexpected Native mapping {paths}")
                        elif paths:
                            if not native_seen:
                                native_seen.append(paths.pop())
                    except OSError:
                        pass
                for row in rows:
                    f.write(json.dumps(row)+"\n")
                if rows:
                    f.flush()
                for cg in groups:
                    try:
                        if resource_events(snap(cg)):
                            errors.append(f"memory or tasks event in {cg}")
                    except FileNotFoundError:
                        if cg==collector_group:
                            raise
                meminfo=Path("/proc/meminfo").read_text()
                available=int(next(line for line in meminfo.splitlines() if line.startswith("MemAvailable:")).split()[1])
                if available<20*1024**2:
                    errors.append("P3 host MemAvailable below original 20 GiB floor")
                if errors:
                    subprocess.run(["systemctl","--user","stop",unit],check=False,capture_output=True)
                    return
                tick+=1
                done.wait(.1)
    def guarded_monitor():
        try:
            monitor()
        except Exception:
            errors.append(traceback.format_exc())
            subprocess.run(["systemctl","--user","stop",unit],check=False,capture_output=True)

    result={}
    thread=threading.Thread(target=guarded_monitor)
    thread.start()
    try:
        with (case/"raw.log").open("xb") as raw, (case/"supervisor.log").open("xb") as err:
            with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=err) as runner:
                for chunk in iter(lambda: runner.stdout.read1(65536),b""):
                    raw.write(chunk)
                rc=runner.wait()
        stage[0]="collect"
        final=read(case/"vm-final.json")
        require(rc==0 and final["service_result"]=="success" and final["exit_status"]=="0",
                f"VM abnormal exit {rc}/{final}")
        require(not resource_events(final["cgroup"]) and not errors and native_seen,"resource/native validation")
        reference=g/"raw/p3-g-open-01"/method/"control-reference/receipts.jsonl" if opened else None
        receipts=case/"receipts.jsonl"
        result=collect(case/"raw.log",case/"audit.sqlite",group,method.split("@")[0],10,
                       emit=receipts,reference=reference,vm_exit=rc)
        if not opened:
            result["parity_compared"]=compare_closed(old.parent/"G0/receipts.jsonl",receipts)
        result.update(method=method,group=group,mode="open" if opened else "closed",status="VERIFIED",
                      native_mapped=native_seen[0])
    finally:
        done.set()
        thread.join()
        finish=monotonic_sample("collector",os.getpid(),collector_group,"complete")
        write(case/"collector-final.json",finish)
        if errors:
            write(case/"monitor-errors.json",errors)
        with (case/"resources.jsonl").open() as f:
            rows=[json.loads(line) for line in f]
        rows.append(finish)
        for filename,when in (("vm-start.json","initial"),("vm-final.json","exit")):
            if (case/filename).is_file():
                row=read(case/filename)
                rows.append(dict(role="vm",stage=when,group=row["group"],cgroup=row["cgroup"],process={}))
        log_csv(case/"resources.csv",rows)
        require(not errors and not resource_events(finish["cgroup"]),str(errors) or "collector resource limit")
    write(case/"result.json",result)
    print(key,result["status"],result["committed"], flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    require(platform.node().lower()=="wssy-thinkstation-p3-tower","P3 native required")
    args.out.mkdir(parents=True)
    for method,group,opened in (("erc721.ownerOf","G1",False),("bigInput.inputSize@524288","G3",False),
                                 ("erc721.ownerOf","G1",True),("bigInput.inputSize@524288","G3",True)):
        smoke(args.root.resolve(),args.out.resolve(),method,group,opened)
