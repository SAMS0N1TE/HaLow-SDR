import shutil
import json
from pathlib import Path
import subprocess
import tempfile
import numpy as np
from scipy.signal import find_peaks

out=Path(__file__).resolve().parents[1]/"data/xiao-frequency"
exe=shutil.which("hackrf_transfer") or "hackrf_transfer"
def spectrum(hz,path):
    args=[exe,"-r",str(path),"-f",str(hz),"-s","8000000","-b","5000000","-l","24","-g","24","-a","0","-p","0","-n","1048576"]
    tx=subprocess.run(args,capture_output=True,timeout=10)
    if tx.returncode:raise RuntimeError(tx.stderr.decode()[-400:])
    a=np.fromfile(path,np.int8).reshape(-1,2)
    z=a[:,0].astype(float)+1j*a[:,1]
    z=z[32768:].reshape(-1,2048)
    psd=np.abs(np.fft.fftshift(np.fft.fft(z*np.hanning(2048),axis=1),axes=1))**2
    return np.fft.fftshift(np.fft.fftfreq(2048,1/8e6))+hz,10*np.log10(np.median(psd,axis=0)+1e-8)

def main():
    rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"reference.iq"
        for mhz in [935.8,929.7,939,947,900.5,895.5,889,881,868.3,865,854,851,806,775,753]:
            center=round(mhz*1e6)
            grid=center+np.arange(-250,251)*4000
            levels=[]
            for off in [-600000,600000]:
                x,y=spectrum(center+off,path)
                v=np.interp(grid,x,y)
                levels.append(v-np.median(v))
            score=np.minimum(*levels)
            idx,prop=find_peaks(score,prominence=7,distance=5)
            peaks=sorted([(int(grid[i]),round(float(score[i]),1)) for i in idx if score[i]>6 and abs(grid[i]-center)>0],key=lambda v:-v[1])[:6]
            rows.append(dict(center=center,peaks=peaks))
            print(mhz,peaks[:3],flush=True)
    (out/"reference-peaks.json").write_text(json.dumps(rows,indent=2))
if __name__=="__main__":main()
