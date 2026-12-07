import sys,re,numpy as np
sys.path.insert(0,sys.argv[0].rsplit('/',1)[0])
from parse_console import parse
for s in parse(sys.argv[1]):
    if 'cw' not in s['label']: continue
    for r in s['rings']:
        meta=r['meta']; w=np.frombuffer(r['data'],dtype='<i2').astype(float); x=w[1::2]+1j*w[0::2]
        x=np.roll(x,-(meta[9]%1800))
        segs=[]
        for k in range(0,1800,225):
            y=x[k:k+225]; Y=np.abs(np.fft.fft((y-y.mean())*np.hanning(225),4096)); j=np.argmax(Y); f=j/4096; f=f-1 if f>.5 else f
            segs.append('%+.3f'%f)
        X=np.abs(np.fft.fft((x-x.mean())*np.hanning(1800),16384))**2; order=np.argsort(X)[::-1]
        peaks=[]
        for j in order:
            f=j/16384; f=f-1 if f>.5 else f
            if all(abs(f-p)>0.004 for p,_ in peaks): peaks.append((f,10*np.log10(X[j]/np.median(X))))
            if len(peaks)==3: break
        print('%-18s cur %6d seg-f %s | top %s'%(s['label'],meta[9],' '.join(segs),' '.join('%+.4f(%.0f)'%p for p in peaks)))
