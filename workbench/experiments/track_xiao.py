import os
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
import numpy as np
from survey_xiao import out, stats, command
from station import Port,get_ring
from reference_scan import spectrum

def ref(hz,path):
    x,y=spectrum(hz,path)
    mask=np.abs(x-935900000)<15000
    bg=(np.abs(x-935900000)<250000)&(~mask)
    i=np.flatnonzero(mask)[np.argmax(y[mask])]
    return dict(hz=int(x[i]),contrast_db=round(float(y[i]-np.median(y[bg])),1))

def measure(p,hz):
    if command(p,hz,1) or stats(p)["hz"]!=hz:raise ValueError(f"Tune failed at {hz}")
    time.sleep(.11)
    base=None
    snapshots=[]
    errors=0
    end=time.monotonic()+3.2
    while time.monotonic()<end:
        try:
            crc,data,cursor,stable=get_ring(p)
        except (TimeoutError,ValueError,StopIteration):
            errors+=1
            continue
        if not stable:continue
        raw=np.frombuffer(data,"<u4")
        if base is not None and crc!=base[0]:
            fresh=raw!=base[1]
            fresh[min(cursor,1800):]=False
            boundary=cursor%1800
            spans=[]
            for a,b in [(0,boundary),(boundary,1800)]:
                spans.extend((np.flatnonzero(np.diff(np.r_[False,fresh[a:b],False])).reshape(-1,2)+a).tolist())
            spans=[s for s in spans if s[1]-s[0]>=128]
            if spans:
                a,b=max(spans,key=lambda s:s[1]-s[0])
                # Longest separate changed span only; sample rows are Q then I.
                v=raw[a:b].view("<i2").reshape(-1,2)
                z=v[:,1].astype(float)+1j*v[:,0]
                fft=abs(np.fft.fft((z-z.mean())*np.hanning(len(z)),4096))**2
                power=10*np.log10(fft+1e-6)
                freqs=np.fft.fftfreq(4096,1e-6)
                top=int(np.argmax(power))
                snapshots.append(dict(crc=f"{crc:08x}", baseline=f"{base[0]:08x}",samples=len(z),
                    peak_offset_hz=round(float(freqs[top])),contrast_db=round(float(power[top]-np.median(power)),1)))
        base=crc,raw
    return dict(center=hz,snapshots=snapshots,read_errors=errors)

def main():
    visits=[]
    with tempfile.TemporaryDirectory() as tmp,closing(Port(os.environ["XIAO_PORT"])) as p:
        path=Path(tmp)/"ref.iq"
        original=stats(p)
        if original["bw"]!=1:raise RuntimeError("Expected initial 1 MHz bandwidth")
        try:
            for i,offset in enumerate([-275000,185000,-130000,305000,85000,-210000]):
                v=measure(p,935900000+offset)
                v["hackrf"]=ref(935900000+(700000 if i%2 else -700000),path)
                visits.append(v)
                hits=sum(abs(r["peak_offset_hz"]+offset)<=60000 for r in v["snapshots"])
                print(v["center"],v["hackrf"],len(v["snapshots"]),hits,flush=True)
        finally:
            result=command(p,original["hz"],original["bw"])
            restored=stats(p)
            (out/"ambient-tracking.json").write_text(json.dumps(dict(visits=visits,restored=restored,restore_status=result),indent=2))
            if result or (restored["hz"],restored["bw"])!=(original["hz"],original["bw"]):raise RuntimeError("restore failed")
if __name__=="__main__":main()
