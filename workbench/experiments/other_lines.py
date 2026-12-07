from reference_scan import out,spectrum
from scipy.ndimage import median_filter
from scipy.signal import find_peaks
from pathlib import Path
import numpy as np
import json,tempfile

with tempfile.TemporaryDirectory() as t:
    path=Path(t)/"ref.iq"
    rows=[]
    for center in np.arange(850000000,902000000,2500000).tolist()+[750500000,776000000,805000000,935950000,943000000,949000000]:
        grid=center+np.arange(-312,313)*4000
        curves=[]
        for off in [-477000,638000]:
            x,y=spectrum(center+off,path)
            y=y-median_filter(y,size=39)
            curves.append(np.interp(grid,x,y))
        score=np.minimum(*curves)
        ids,_=find_peaks(score,distance=4,prominence=6)
        peaks=sorted([(int(grid[i]),round(float(score[i]),1)) for i in ids if score[i]>=7],key=lambda x:-x[1])[:8]
        rows.append(dict(center=center,peaks=peaks))
        if peaks:print(center,peaks[:4],flush=True)
    (out/"additional-reference-peaks.json").write_text(json.dumps(rows,indent=2))
