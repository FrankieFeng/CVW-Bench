"""Exec the frozen ELF. ExecStopPost records final VM cgroup counters."""
import json
import os
from pathlib import Path
import sys

from resources import ancestors, membership, snap, verify_limits, write

mode,path=sys.argv[1:]
path=Path(path)
cg=membership(os.getpid())
stats=snap(cg)
if mode=="exit":
    write(path/"vm-final.json",dict(group=cg,cgroup=stats,
          service_result=os.environ.get("SERVICE_RESULT"),exit_code=os.environ.get("EXIT_CODE"),
          exit_status=os.environ.get("EXIT_STATUS")))
else:
    verify_limits(stats)
    plan=json.loads((path/"launch.json").read_text())
    write(path/"vm-start.json",dict(pid=os.getpid(),group=cg,ancestors=ancestors(cg),
          cgroup=stats, stdout=os.readlink("/proc/self/fd/1")))
    os.chdir(path)
    os.execve(plan["argv"][0],plan["argv"],os.environ | plan["env"])
