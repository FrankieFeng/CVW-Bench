"""Exercise exact UUID and receipt validation, plus large streamed input."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import resource
import tempfile
import unittest

from collector import collect

PAYLOAD=dict(tx_id="0"*64, index=0, method="erc721.ownerOf", gas=26, invoke_ns=50,
             result={"gas_used":26,"result":"constant"},
             calls=[{"tx_id":"0"*64,"gas":26,"code":0,"invoke_ns":50}],
             rwset={"tx_id":"0"*64}, block_context={"position":0})

def generate(path,count):
    with path.open("x") as f:
        f.write('STEP53_G_GROUP {"group":"G1","bulk":false}\n')
        for i in range(6):
            uid=f"{i:032x}"
            f.write(f"new instance id: {uid}\nCallDeallocate site=CloseInstance instance_id={uid}\n")
        for i in range(count):
            uid=f"{i+6:032x}"
            tx=f"{i:064x}"
            row=deepcopy(PAYLOAD)
            row.update(tx_id=tx,index=i)
            row["calls"][0]["tx_id"]=row["rwset"]["tx_id"]=tx
            row["block_context"]["position"]=i
            f.write(f"new instance id: {uid}\nSTEP51_INSTANCE tx={tx} id={uid} reuse=false create_fresh=true\n"
                    f"CallDeallocate site=CloseInstance instance_id={uid}\n")
            f.write("BENCH_RECEIPT "+json.dumps(row)+"\n")
            timing=dict(tx_id=tx,index=i,e2e_ns=220,request_acquire_ns=70,
                        acquire_ns=20,start_ns=10,marshal_ns=5,allocate_ns=2,move_ns=1,close_ns=15)
            f.write("STEP53_G_REQUEST "+json.dumps(timing)+"\n")
        for i in range(4):
            uid=f"{i+count+6:032x}"
            f.write(f"new instance id: {uid}\nSTEP53_G_DISCARD id={uid}\n")
        f.write(f'STEP51_WINDOW {{"targets":{count},"duration_ns":{count*220}}}\n')
        f.write(f"STEP53_INVENTORY cap=4 produced={count+4} consumed={count} closed={count} discarded=4 depth=0\n")
        f.write("STEP53_INV_WAIT_VALUES [")
        for i in range(count):
            f.write("," if i else "")
            f.write("7")
        f.write(']\nVM_ONLY_SHUTDOWN {"drained":true}\n--- PASS: TestVMOnlyBenchmark (0.01s)\nPASS\n')

class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        generate(self.path/"raw",2)
        self.raw=self.path/"raw"

    def run_case(self,**kw):
        return collect(self.raw,self.path/"audit.sqlite","G1","erc721.ownerOf",2,**kw)

    def edit(self,before,after):
        self.raw.write_text(self.raw.read_text().replace(before,after,1))

    def test_ok(self):
        row=self.run_case()
        self.assertEqual((12,2,8,4,.007,50/1e6),
                         tuple(row[k] for k in ("created","consumed","closed","discarded","get_p95_us","p50_ms")))

    def test_close_missing(self):
        self.edit("CallDeallocate site=CloseInstance instance_id="+"0"*31+"6\n","")
        with self.assertRaisesRegex(ValueError,"unbalanced instance"):self.run_case()

    def test_double_close(self):
        line="CallDeallocate site=CloseInstance instance_id="+"0"*31+"6\n"
        self.edit(line,line*2)
        with self.assertRaisesRegex(ValueError,"duplicate closed"):self.run_case()

    def test_duplicate_creation(self):
        line="new instance id: "+"0"*31+"6\n"
        self.edit(line,line*2)
        with self.assertRaisesRegex(ValueError,"duplicate created"):self.run_case()

    def test_duplicate_consume(self):
        line=next(line for line in self.raw.read_text().splitlines(keepends=True) if line.startswith("STEP51_INSTANCE "))
        self.edit(line,line*2)
        with self.assertRaisesRegex(ValueError,"duplicate taken"):self.run_case()

    def test_inventory_discard_missing(self):
        self.edit("STEP53_G_DISCARD id="+"0"*31+"8\n","")
        with self.assertRaisesRegex(ValueError,"unbalanced instance"):self.run_case()

    def test_duplicate_receipt(self):
        line=next(line for line in self.raw.read_text().splitlines(keepends=True) if line.startswith("BENCH_RECEIPT "))
        self.edit(line,line*2)
        with self.assertRaisesRegex(ValueError,"UNIQUE constraint"):self.run_case()

    def test_corrupt_receipt(self):
        self.edit("BENCH_RECEIPT {","BENCH_RECEIPT x{")
        with self.assertRaisesRegex(ValueError,"Expecting value"):self.run_case()

    def test_missing_receipt(self):
        line=next(line for line in self.raw.read_text().splitlines(keepends=True) if line.startswith("BENCH_RECEIPT "))
        self.edit(line,"")
        with self.assertRaisesRegex(ValueError,"receipt/window count"):self.run_case()

    def test_abnormal_exit(self):
        with self.assertRaisesRegex(ValueError,"VM exit status 42"):self.run_case(vm_exit=42)

    def test_drain(self):
        self.edit('"drained":true','"drained":false')
        with self.assertRaisesRegex(ValueError,"completed Pool drain"):self.run_case()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--scale",type=int)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    if args.scale:
        args.out.mkdir(parents=True)
        generate(args.out/"raw.log",args.scale)
        result=collect(args.out/"raw.log",args.out/"audit.sqlite","G1","erc721.ownerOf",args.scale,
                       emit=args.out/"receipts.jsonl")
        assert result["committed"]==args.scale and result["created"]==args.scale+10
        assert result["closed"]==args.scale+6 and result["discarded"]==4
        result.update(peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,status="VERIFIED")
        (args.out/"result.json").write_text(json.dumps(result,indent=2)+"\n")
        print(json.dumps(result),flush=True)
    else:
        unittest.main(argv=[__file__],verbosity=2)
