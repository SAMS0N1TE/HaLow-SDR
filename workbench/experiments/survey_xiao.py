import os
from contextlib import closing
import json
from pathlib import Path
import sys
import time

pkg=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(pkg))
from station import Port, get_stats

out=pkg/"data/xiao-frequency"
out.mkdir(exist_ok=True)

def stats(p):
    for attempt in range(3):
        try:
            return get_stats(p)
        except (ValueError,TimeoutError):
            if attempt==2: raise
            time.sleep(.15)

def command(p,hz,bw):
    reply=p.query(f"tune {hz} {bw} 1 0")
    matches=[s.split() for s in reply if s.startswith(f"TUNE {hz} {bw} 1 0 ")]
    if len(matches)!=1: raise RuntimeError(repr(reply)[:180])
    return int(matches[0][5])

def main():
    rows=[]
    with closing(Port(os.environ["XIAO_PORT"])) as p:
        orig=stats(p)
        if orig["bw"]!=1: raise ValueError("Sweep expects a 1 MHz initial receive channel")
        def visit(h):
            status=command(p,h,1)
            time.sleep(.06)
            a=stats(p)
            ok=status==0 and a["hz"]==h and a["bw"]==1
            rows.append(dict(request=h,status=status,readback=a["hz"],bw=a["bw"],noise=a["noise"],accepted=ok))
            return ok
        try:
            for mhz in [315,433.92,470,600,700,730,740,750,760,780,800,820,840,850,863,868.3,880,890,900,902.5,903,905,915,925,927.5,928,930,935.9,940,945,950,955,960,980,1000,1090]:
                visit(round(mhz*1e6))
            good=[r["request"] for r in rows if r["accepted"]]
            for edge,direction in ((min(good),-1),(max(good),1)):
                bad=min((r["request"] for r in rows if not r["accepted"] and (r["request"]-edge)*direction>0),key=lambda x:abs(x-edge))
                ok=edge
                while abs(ok-bad)>100000:
                    mid=((ok+bad)//200000)*100000
                    if visit(mid): ok=mid
                    else: bad=mid
                for f in [bad,ok,bad,ok]:visit(f)
        finally:
            ret=command(p,orig["hz"],orig["bw"])
            restored=stats(p)
            (out/"tuning.json").write_text(json.dumps(dict(initial=orig,restored=restored,restore_status=ret,visits=rows),indent=2))
            if ret or (restored["hz"],restored["bw"])!=(orig["hz"],orig["bw"]):raise RuntimeError("Restore failed")
    print([(r['request']/1e6,r['status'],r['accepted']) for r in rows])
if __name__=="__main__":main()
