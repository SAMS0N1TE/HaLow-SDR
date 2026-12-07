import json
from pathlib import Path
import sys
import numpy as np

pkg = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(pkg))
import burst_demod as dsp

run=pkg/"data/hackrf-fsk-run3"
out=pkg/"data/hackrf-replay-examples"
out.mkdir(exist_ok=True)
words=json.loads((run/"run.json").read_text())["words"]
rows=json.loads((run/"decode.json").read_text())["clips"]
best={}
with np.load(run/"clips.npz") as data:
    for r in rows:
        w=r["phase"]
        if w not in words or not r["scores"][w]["matches"]: continue
        s=r["scores"][w]; start=s["sample"]
        a=data[r["key"]][start:start+160]; z=dsp.signal(a)
        # Select the strongest separation after testing multiple midpoints on this known example.
        for mid in range(-280000,-119999,5000):
            bits=dsp.slice_fsk(z,1000000,200000,mid,0,False,100000)
            if len(bits)!=32 or f"{int(bits,2):08x}"!=words[w]: continue
            y=z.reshape(-1,5); t=-2j*np.pi*np.arange(5)/1e6
            one=abs(y@np.exp(t*(mid+100000))); zero=abs(y@np.exp(t*(mid-100000)))
            margin=float(np.quantile(abs(one-zero)/(one+zero+1e-10),.2))
            key=f"{r['board']}-{w}"
            if key in best and best[key]['margin']>=margin: continue
            best[key]=dict(board=r['board'],word=w,hex=words[w],crc=r["crc"],key=r["key"],sample_in_clip=start,mid_hz=mid,margin=margin,raw_file=key+".cs16")
            a.astype("<i2").tofile(out/(key+".cs16"))
(out/"examples.json").write_text(json.dumps(best,indent=2))
print(best)
