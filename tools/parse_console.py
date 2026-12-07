import sys, zlib


def parse(path):
    """Split a lab console log into labelled sets of CRC-checked ring captures."""
    sets = []; cur = None; rows = {}; meta = None
    for line in open(path, encoding='utf-8', errors='replace'):
        line = line.rstrip('\n')
        if line.startswith('# SET '):
            cur = dict(label=line[6:], rings=[]); sets.append(cur); continue
        ts, _, body = line.partition(' ')
        if body.startswith('RINGMETA '):
            meta = [int(x, 16) if i in (4, 6, 8) else int(x) for i, x in enumerate(body.split()[1:])]; rows = {}
        elif body.startswith('RING ') and meta is not None:
            _, off, h = body.split(); rows[int(off)] = bytes.fromhex(h)
        elif body.startswith('RINGCRC ') and meta is not None:
            _, crc, n = body.split(); data = b''.join(rows[o] for o in sorted(rows))
            assert len(data) == int(n) == 7200 and zlib.crc32(data) == int(crc, 16)
            if cur is not None:
                cur['rings'].append(dict(meta=meta, data=data, host=float(ts)))
            meta = None
    return sets


if __name__ == '__main__':
    for s in parse(sys.argv[1]):
        print(s['label'], len(s['rings']))
