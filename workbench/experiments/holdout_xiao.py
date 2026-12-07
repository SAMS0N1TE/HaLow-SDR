import os
from track_xiao import measure, command, stats, Port, out
from contextlib import closing
import json,sys

def main():
    target=int(sys.argv[1])
    visits=[]
    with closing(Port(os.environ["XIAO_PORT"])) as p:
        original=stats(p)
        if original["bw"]!=1:raise RuntimeError("Unexpected starting bandwidth")
        try:
            for delta in [-190000,95000,-310000,-45000,195000,-235000,58000,-130000]:
                v=measure(p,target+delta)
                visits.append(v)
                print(v["center"],len(v["snapshots"]),flush=True)
        finally:
            result=command(p,original["hz"],original["bw"])
            restored=stats(p)
            (out/f"holdout-{target}.json").write_text(json.dumps(dict(predicted_hz=target,visits=visits,initial=original,restored=restored,restore_status=result),indent=2))
            if result or (restored["hz"],restored["bw"])!=(original["hz"],original["bw"]):raise RuntimeError("restore failed")
if __name__=="__main__":main()
