# -*- coding: utf-8 -*-
"""按记录序号提取每位置精确朝向。"""
import re, struct, subprocess, math, json
from pathlib import Path

FFMPEG = r"D:\Program Files\Softdeluxe\Free Download Manager\ffmpeg.exe"
TMP = Path(r"F:\大疆全景实现\全景地图\tmp")
TMP.mkdir(exist_ok=True)
TIME_FILE = Path(r"F:\大疆全景实现\位置示意图\位置对应视频时间.txt")
DUR = {"0002": 38.19, "0003": 49.58, "0004": 40.34}

def read_varint(b, i):
    r=0; shift=0
    while True:
        c=b[i]; i+=1; r|=(c&0x7F)<<shift
        if not (c&0x80): break
        shift+=7
    return r, i

def skip(b,i,wt):
    if wt==0: _,i=read_varint(b,i)
    elif wt==1: i+=8
    elif wt==2: L,i=read_varint(b,i); i+=L
    elif wt==5: i+=4
    return i

def parse_quat(sub):
    v=[0.0]*4; i=0; n=len(sub)
    while i<n:
        tag,i=read_varint(sub,i); fn=tag>>3; wt=tag&7
        if wt==5 and 1<=fn<=4: v[fn-1]=struct.unpack('<f',sub[i:i+4])[0]; i+=4
        else: i=skip(sub,i,wt)
    return v

def parse_record(payload):
    i=0; n=len(payload); quat=None
    while i<n:
        tag,i=read_varint(payload,i); fn=tag>>3; wt=tag&7
        if wt==2:
            L,i=read_varint(payload,i); sub=payload[i:i+L]; i+=L
            if fn==2:
                j=0; m=len(sub)
                while j<m:
                    t2,j=read_varint(sub,j); f2=t2>>3; w2=t2&7
                    if w2==2:
                        L2,j=read_varint(sub,j); s2=sub[j:j+L2]; j+=L2
                        if f2==9: quat=parse_quat(s2)
                    else: j=skip(sub,j,w2)
        else: i=skip(payload,i,wt)
    return quat

def parse_stream(b):
    out=[]; i=0; n=len(b)
    while i<n:
        tag,i=read_varint(b,i); fn=tag>>3; wt=tag&7
        if wt==2:
            L,i=read_varint(b,i); payload=b[i:i+L]; i+=L
            if fn==3:
                q=parse_record(payload)
                if q is not None: out.append(q)
        else: i=skip(b,i,wt)
    return out

def yaw(q):
    w,x,y,z=q[0],q[1],q[2],q[3]
    return math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))

def heading(q):
    return math.pi/2 - yaw(q)

def parse_t(s):
    s=s.replace('：',':').strip(); parts=[p for p in s.split(':') if p.strip()!='']
    return (int(parts[0])+int(parts[1])/100.0) if len(parts)==2 else float(s)

jobs=[]; vid=None; vid_id='0000'
for line in TIME_FILE.read_text(encoding='utf-8').splitlines():
    m=re.search(r'(.+?\.OSV)', line, re.I)
    if m:
        vid=re.sub(r'^.*视频[：:]\s*','',m.group(1)).strip()
        mm=re.search(r'_(\d{4})_D\.OSV', vid); vid_id=mm.group(1) if mm else '0000'
        continue
    m=re.search(r'位置\s*(\d+)\s*(\d*)\s*[——\-\—]*\s*(\d+[:：]\d+)', line)
    if m and vid:
        jobs.append((vid, vid_id, int(m.group(1)+m.group(2)), parse_t(m.group(3))))

result={}
cache={}
for vid, vid_id, pos, t in jobs:
    if vid_id not in cache:
        binpath=TMP/("djmd_%s.bin"%vid_id)
        if not binpath.exists():
            subprocess.run([FFMPEG,"-y","-i",vid,"-map","0:3","-c","copy","-f","data",str(binpath)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        cache[vid_id]=parse_stream(binpath.read_bytes())
    quats=cache[vid_id]
    N=len(quats); D=DUR.get(vid_id, 40.0)
    idx=max(0, min(N-1, int(round(t/D*N))))
    result["%s_%d"%(vid_id,pos)]=heading(quats[idx])

out=Path(r"F:\大疆全景实现\全景地图\headings_per_pos.json")
out.write_text(json.dumps(result), encoding='utf-8')
print("提取 %d 个位置" % len(result))
for k in ["0002_1","0002_4","0002_7","0002_12","0003_1","0003_9","0004_1","0004_16"]:
    if k in result: print("  %s: %.2f°" % (k, math.degrees(result[k])))