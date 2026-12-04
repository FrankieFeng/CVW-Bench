"""Stream frozen Step53-G logs and audit exact lifecycle identities on disk."""
import itertools
import json
import math
from pathlib import Path
import re
import sqlite3
from statistics import median

CACHE_KIB = 8192
MAX_LINE = 16 * 1024 * 1024
JSON = json.JSONDecoder()
TAGS = (
    "BENCH_RECEIPT ", "STEP53_G_REQUEST ", "STEP51_WINDOW ", "VM_ONLY_SHUTDOWN ",
    "STEP53_G_GROUP ", "STEP53_G_OFFER ", "STEP53_INV_WAIT_VALUES ",
    "STEP53_INVENTORY ", "STEP53_INVENTORY_FAILURE ", "STEP51_INSTANCE ",
    "new instance id: ", "CallDeallocate site=CloseInstance instance_id=",
    "STEP53_G_DISCARD id=",
)
EVENT = re.compile("|".join(map(re.escape, TAGS)))
TX = r"[0-9a-f]{64}"
UUID = r"[0-9a-f]{32}"
LINK = re.compile(rf"({TX}) id=({UUID}) reuse=false create_fresh=true\b")
WAIT = re.compile(r"(\d+)\s*([,\]])\s*")
STAGES = ("acquire", "start", "marshal", "allocate", "move", "close")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def lines(path):
    with path.open("rb") as stream:
        for number in itertools.count(1):
            line = stream.readline(MAX_LINE + 1)
            if not line:
                break
            require(len(line) <= MAX_LINE and line.endswith(b"\n"),
                    f"{path}:{number}: oversized or unterminated record")
            yield number, line


def events(line):
    offset = 0
    while match := EVENT.search(line, offset):
        tag, offset = match[0], match.end()
        if tag in TAGS[:6]:
            value, offset = JSON.raw_decode(line, offset)
            yield tag, value
        elif tag == TAGS[6]:
            # Frozen ELF emits a single array. Parse integer tokens without decoding an array.
            require(line[offset:offset + 1] == "[", "missing wait array start")
            offset += 1
            if line[offset:offset + 1] == "]":
                offset += 1
            else:
                while True:
                    item = WAIT.match(line, offset)
                    require(item, "malformed wait array")
                    yield tag, int(item[1])
                    offset = item.end()
                    if item[2] == "]":
                        break
            yield tag, None
        else:
            following = EVENT.search(line, offset)
            end = following.start() if following else len(line)
            yield tag, line[offset:end].strip()
            offset = end


def canonical(row, repeated=False):
    row.pop("invoke_ns")
    for call in row["calls"]:
        call.pop("invoke_ns")
        if repeated:
            call.pop("tx_id", None)
    if repeated:
        row.pop("tx_id")
        row.pop("index")
        row["block_context"].pop("position")
        row["rwset"].pop("tx_id")
    for key in ("tx_reads", "tx_writes"):
        if key in row["rwset"]:
            row["rwset"][key].sort(key=lambda x: json.dumps(x, sort_keys=True))
    return row


def compare_closed(reference, candidate):
    count = 0
    for count, pair in enumerate(itertools.zip_longest(lines(reference), lines(candidate)), 1):
        a, b = pair
        require(a is not None and b is not None, f"parity count discrepancy at receipt {count}")
        a, b = canonical(json.loads(a[1])), canonical(json.loads(b[1]))
        require(a == b, f"parity receipt {count} tx={b['tx_id']} keys="
                       f"{sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))}")
    return count


def validate_receipt(row, method):
    tx = row["tx_id"]
    require(re.fullmatch(TX, tx) and row["rwset"]["tx_id"] == tx, f"receipt TxID {tx}")
    require(row["method"] == method and row["result"].get("code", 0) == 0
            and row["result"]["gas_used"] == row["gas"], f"receipt result/Gas {tx}")
    require(row["calls"] and row["calls"][0]["tx_id"] == tx
            and row["calls"][0]["code"] == 0 and row["calls"][0]["gas"] == row["gas"],
            f"root Invoke result/Gas {tx}")
    require(isinstance(row["invoke_ns"], int) and row["invoke_ns"] > 0, f"Invoke duration {tx}")


def schema(db):
    db.executescript(f"""
        PRAGMA cache_size=-{CACHE_KIB};
        PRAGMA temp_store=FILE;
        PRAGMA mmap_size=0;
        CREATE TABLE lifecycle (
            id TEXT PRIMARY KEY, created INTEGER, closed INTEGER, discarded INTEGER,
            tx TEXT UNIQUE, taken INTEGER UNIQUE
        ) WITHOUT ROWID;
        CREATE TABLE receipts (
            tx TEXT PRIMARY KEY, ordinal INTEGER UNIQUE, line INTEGER, gas INTEGER, invoke INTEGER
        ) WITHOUT ROWID;
        CREATE TABLE requests (
            tx TEXT PRIMARY KEY, ordinal INTEGER UNIQUE, e2e INTEGER, wait INTEGER,
            acquire INTEGER, start INTEGER, marshal INTEGER, allocate INTEGER, move INTEGER, close INTEGER
        ) WITHOUT ROWID;
        CREATE TABLE waits (ordinal INTEGER PRIMARY KEY, ns INTEGER);
    """)


def sample(db, source, column, count, ranks):
    return [
        db.execute(f"SELECT {column} FROM {source} ORDER BY {column} LIMIT 1 OFFSET ?", (rank,)).fetchone()[0]
        for rank in ranks
    ]


def quantiles(db, source, column, count):
    return sample(db, source, column, count, [math.ceil(q*count)-1 for q in (.50,.95,.99)])


def summarize(db, single, expected, group, receipt_count, linked, wait_count, drain_pass):
    require(drain_pass and single["VM_ONLY_SHUTDOWN "]["drained"] is True, "missing Go PASS or completed Pool drain")
    require(single["STEP53_G_GROUP "] == {"group":group,"bulk":group in ("G2","G3")}, "ELF group flags")
    window = single["STEP51_WINDOW "]
    require(receipt_count == window["targets"] and receipt_count > 0 and window["duration_ns"] > 0,
            "receipt/window count")
    if "STEP53_G_OFFER " in single:
        offer = single["STEP53_G_OFFER "]
        require(offer["offered"] == offer["rate"]*offer["seconds"] == offer["submitted"]+offer["dropped"]
                and offer["completed"] == offer["submitted"] == receipt_count, "open-loop offer/receipt counts")
        if expected is not None:
            require(expected == offer["offered"], "unexpected offered quantity")
    else:
        require(receipt_count == expected, "fixture receipt count")
    for sql, reason in (
        ("SELECT id FROM lifecycle WHERE created IS NULL OR (closed IS NULL)=(discarded IS NULL) "
         "OR (tx IS NOT NULL AND (closed IS NULL OR taken<created OR closed<taken)) "
         "OR closed<created OR discarded<created LIMIT 1", "unbalanced instance lifecycle"),
        ("SELECT r.tx FROM receipts r LEFT JOIN lifecycle l ON l.tx=r.tx "
         "LEFT JOIN requests q ON q.tx=r.tx WHERE l.tx IS NULL OR q.tx IS NULL OR r.ordinal!=q.ordinal LIMIT 1",
         "receipt missing consume/request or index mismatch"),
        ("SELECT q.tx FROM requests q LEFT JOIN receipts r ON r.tx=q.tx WHERE r.tx IS NULL LIMIT 1",
         "request missing receipt"),
    ):
        row = db.execute(sql).fetchone()
        require(row is None, f"{reason}: {row}")
    created, consumed, closed, discarded = db.execute(
        "SELECT count(*),count(tx),count(closed),count(discarded) FROM lifecycle"
    ).fetchone()
    require(consumed == linked and closed-consumed == 6, "legacy/verifier count")
    result = dict(committed=receipt_count, created=created, consumed=consumed, closed=closed,
                  discarded=discarded, target_uuids=receipt_count, pool_verification=1,
                  legacy_pool_drained=5, drained=True)
    if group in ("G1","G3"):
        inventory = single["STEP53_INVENTORY "]
        require(inventory["cap"] == 4 and inventory["depth"] == 0 and inventory["produced"] == created-6
                and inventory["consumed"] == inventory["closed"] == consumed
                and inventory["discarded"] == discarded and wait_count == consumed, "inventory/UUID/wait counters")
        target_waits = ("waits JOIN (SELECT tx, row_number() OVER (ORDER BY taken) AS ordinal "
                        "FROM lifecycle WHERE tx IS NOT NULL) used USING (ordinal) JOIN receipts ON receipts.tx=used.tx")
        for q,value in zip((50,95,99),quantiles(db, target_waits, "ns", receipt_count)):
            result[f"get_p{q}_us"] = value/1000
        result["inventory"] = inventory
    else:
        require(not discarded and not wait_count, "unexpected inventory events")
    result["gas_values"] = json.dumps([r[0] for r in db.execute("SELECT DISTINCT gas FROM receipts ORDER BY gas")])
    total, = db.execute("SELECT sum(invoke) FROM receipts").fetchone()
    result.update(tps=receipt_count*1e9/total, wall_tps=receipt_count*1e9/window["duration_ns"])
    med = sample(db,"receipts","invoke",receipt_count,[(receipt_count-1)//2,receipt_count//2])
    _,p95,p99 = quantiles(db,"receipts","invoke",receipt_count)
    result.update(p50_ms=median(med)/1e6,p95_ms=p95/1e6,p99_ms=p99/1e6)
    for prefix,column in (("e2e","e2e"),("request_acquire","wait")):
        for q,value in zip((50,95,99),quantiles(db,"requests",column,receipt_count)):
            result[f"{prefix}_p{q}_ms"]=value/1e6
    for stage,total in zip(STAGES, db.execute("SELECT "+",".join(f"sum({k})" for k in STAGES)+" FROM requests").fetchone()):
        result[f"{stage}_us"]=total/receipt_count/1000
    return result


def collect(raw, database, group, method, expected, *, archived=None, emit=None, reference=None,
            partial_archive=False, vm_exit=0):
    require(vm_exit == 0, f"VM exit status {vm_exit}; see {raw}")
    require(not database.exists(), f"index already exists: {database}")
    db = sqlite3.connect(database)
    receipt_count = linked = wait_count = archive_count = 0
    single = {}
    go_pass = test_pass = False
    old = lines(archived) if archived else iter(())
    try:
        schema(db)
        output = emit.open("x") if emit else None
        ref = canonical(json.loads(next(lines(reference))[1]), repeated=True) if reference else None
        for number, raw_line in lines(raw):
            line = raw_line.decode(errors="replace")
            require(line.strip() != "FAIL" and not line.startswith(("--- FAIL:", "panic:", "fatal error:")),
                    f"Go failure: {line.strip()}")
            go_pass |= line.strip() == "PASS"
            test_pass |= line.startswith("--- PASS: TestVMOnlyBenchmark ")
            for tag, value in events(line):
                if tag == "BENCH_RECEIPT ":
                    validate_receipt(value, method)
                    receipt_count += 1
                    db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",
                               (value["tx_id"],value["index"],number,value["gas"],value["invoke_ns"]))
                    if item := next(old,None):
                        archive_count += 1
                        try:
                            previous = json.loads(item[1])
                        except ValueError:
                            require(partial_archive and next(old,None) is None,
                                    f"{archived}:{item[0]} malformed stored receipt")
                            archive_count -= 1
                        else:
                            require(previous == value, f"{archived}:{item[0]} differs for {value['tx_id']}")
                    elif archived:
                        require(partial_archive, f"{archived}: missing stored receipt {receipt_count}")
                    if output:
                        output.write(json.dumps(value)+"\n")
                    if ref is not None:
                        require(canonical(value,repeated=True) == ref, f"open parity mismatch at receipt {receipt_count}")
                elif tag == "STEP53_G_REQUEST ":
                    db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (value["tx_id"], value["index"], value["e2e_ns"],value["request_acquire_ns"],
                                *(value[k+"_ns"] for k in STAGES)))
                elif tag == "STEP51_INSTANCE ":
                    match = LINK.fullmatch(value.removeprefix("tx="))
                    require(match, f"invalid fresh consume event {value}")
                    tx, ident = match.groups()
                    linked += 1
                    upsert(db, ident, "taken", number, tx)
                elif tag in TAGS[-3:]:
                    field = dict(zip(TAGS[-3:], ("created","closed","discarded")))[tag]
                    ident = value.split()[0]
                    require(re.fullmatch(UUID,ident), f"invalid {field} UUID {value}")
                    upsert(db, ident, field, number)
                elif tag == "STEP53_INV_WAIT_VALUES " and value is not None:
                    wait_count += 1
                    db.execute("INSERT INTO waits VALUES (?,?)",(wait_count,value))
                elif tag == "STEP53_INVENTORY_FAILURE ":
                    raise ValueError(f"inventory failure {value}")
                else:
                    require(tag not in single, f"duplicate summary {tag}")
                    single[tag] = (dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",value))
                                   if tag == "STEP53_INVENTORY " else value)
            if number % 8192 == 0:
                db.commit()
        require(next(old,None) is None, f"{archived}: extra stored receipt")
        db.commit()
        result = summarize(db,single,expected,group,receipt_count,linked,wait_count,go_pass and test_pass)
        result.update(archived_receipts_matched=archive_count,
                      parity_compared=receipt_count if ref is not None else 0,
                      archived_stream_complete=archived is not None and archive_count==receipt_count)
        return result
    except Exception as exc:
        raise ValueError(f"{raw}:{locals().get('number',0)}: {exc}") from exc
    finally:
        if locals().get("output"):
            output.close()
        db.close()


def upsert(db, ident, field, number, tx=None):
    sql = f"""INSERT INTO lifecycle (id,{field},tx) VALUES (?,?,?)
              ON CONFLICT(id) DO UPDATE SET {field}=excluded.{field},
                 tx=coalesce(excluded.tx,lifecycle.tx) WHERE lifecycle.{field} IS NULL"""
    require(db.execute(sql,(ident,number,tx)).rowcount == 1, f"duplicate {field} UUID {ident}")
