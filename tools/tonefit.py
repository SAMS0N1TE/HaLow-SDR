import sys,numpy as np
sys.path.insert(0,sys.argv[0].rsplit('/',1)[0])
from parse_console import parse
def tone(data, cursor, lanes='lo=I'):
    w=np.frombuffer(data,dtype='<i2').astype(np.float64)
    lo,hi=w[0::2],w[1::2]
    x=lo+1j*hi if lanes=='lo=I' else hi+1j*lo
    x=np.roll(x,-(cursor%1800))          # oldest sample first
    X=np.fft.fft((x-x.mean())*np.hanning(1800),16*1800); k=np.argmax(abs(X)); f=k/len(X); f=f-1 if f>0.5 else f
    P=abs(X)**2; snr=10*np.log10(P.max()/np.median(P))
    # refine with phase slope after removing the tone estimate
    n=np.arange(1800); y=x*np.exp(-2j*np.pi*f*n)
    ph=np.unwrap(np.angle(np.convolve(y,np.ones(64)/64,'valid')))
    slope=np.polyfit(np.arange(len(ph)),ph,1)[0]/(2*np.pi)
    return f+slope, snr
if __name__=="__main__":
  for s in parse(sys.argv[1]):
      for r in s['rings']:
          m=r['meta']
          if m[7]>1500 or 'cw' in s['label']:
              for lanes in ('lo=I','hi=I'):
                  f,snr=tone(r['data'],m[9],lanes)
                  print(s['label'],'cursor',m[7],m[9],lanes,'f_norm %+.5f'%f,'SNR %.1f dB'%snr, ' -> at 1 MS/s %+.2f kHz'%(f*1e3))
