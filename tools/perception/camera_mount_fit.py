#!/usr/bin/env python3
# 한글: 여러 팔 자세의 카메라 바닥 측정(camera_tf_pose.py 결과)으로 카메라 장착 오차·관절 영점·차체 기울기 모델을 맞춘다.
#       읽기 전용(로봇 동작 없음). troubleshooting/068. 2026-12-06: 장착 회전+위치 4개로 법선 1.7°, 높이 2.8 mm.
"""Fit camera mount / joint offset / base tilt models to camera_tf_pose.py results (read-only).

  xacro src/jetrover_description/urdf/jetrover.xacro > /tmp/jr.urdf
  python3 tools/perception/camera_mount_fit.py /tmp/jr.urdf TAPE.txt DIR [DIR ...]

TAPE.txt lines: "<pose> tape <height_m>". Prints the fit of each model, leave-one-pose-out errors of the
mount model and the corrected depth_cam_joint origin. Optical offset (depth_cam_link -> optical frame) is
the driver's TF measured on 2026-12-06.
"""
import sys, json, glob, math, itertools, numpy as np
from scipy.optimize import least_squares
sys.path.insert(0,'src/jetrover_manipulation/scripts')
from servo_cartesian_bridge import load_chain, fk
u=open(sys.argv[1]).read()
x,y,z,w=0.502,-0.499,0.500,-0.498; nq=math.sqrt(x*x+y*y+z*z+w*w); x,y,z,w=x/nq,y/nq,z/nq,w/nq
Ropt=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
topt=np.array([0.001,-0.013,0.0])
chain=load_chain(u,'base_footprint','depth_cam_link')
tape={l.split()[0]:float(l.split()[2]) for l in open(sys.argv[2])}
files=[f for dd in sys.argv[3:] for f in sorted(glob.glob(dd + '/pose_*.json')) if 'j3p' not in f]
groups={}
for f in files:
    d=json.load(open(f)); q=d['arm_joints']
    if 'joint1' not in q: print('skip',f); continue
    if d['tilt_error_deg'] > 30: print('outlier',f,d['tilt_error_deg']); continue
    key=tuple(round(q[j],2) for j in ('joint1','joint2','joint3','joint4'))
    groups.setdefault(key,[]).append(d)
data=[]
for key,ds in groups.items():
    n=np.mean([d['normal_measured'] for d in ds],0); n/=np.linalg.norm(n)
    q={j:np.mean([d['arm_joints'][j] for d in ds]) for j in ds[0]['arm_joints']}
    name=ds[0].get('pose','?')
    data.append(dict(key=key,n=n,h=np.mean([d['camera_height_measured_m'] for d in ds]),q=q,cnt=len(ds),inl=np.mean([d['inlier_fraction'] for d in ds])))
def R(ax,t):
    c,s=math.cos(t),math.sin(t)
    return {'x':np.array([[1,0,0],[0,c,-s],[0,s,c]]),'y':np.array([[c,0,s],[0,1,0],[-s,0,c]]),'z':np.array([[c,-s,0],[s,c,0],[0,0,1]])}[ax]
NAMES=['mount_pitch','mount_roll','mount_dx','mount_dz','off_j2','off_j3','off_j4','tilt_roll','tilt_pitch','gain_j3']
def predict(p, d):
    P=dict(zip(NAMES,p))
    q=dict(d['q']); q['joint2']+=P['off_j2']; q['joint3']=q['joint3']*(1+P['gain_j3'])+P['off_j3']; q['joint4']+=P['off_j4']
    T=fk(chain,q)
    M=np.eye(4); M[:3,:3]=R('y',P['mount_pitch'])@R('x',P['mount_roll']); M[:3,3]=[P['mount_dx'],0,P['mount_dz']]
    Tc=T@M; Rc=Tc[:3,:3]@Ropt; pc=Tc[:3,:3]@topt+Tc[:3,3]
    Rt=R('x',P['tilt_roll'])@R('y',P['tilt_pitch'])
    n=(Rt@Rc).T@np.array([0,0,1.0]); h=(Rt@pc)[2]
    return n,h
def resid(free, which):
    p=np.zeros(len(NAMES)); p[which]=free; out=[]
    for d in data:
        n,h=predict(p,d)
        out+=list((n-d['n'])*180/math.pi)+[(h-d['h'])*1000/10]   # 1 deg ~ 10 mm weight
    return np.array(out)
def show(label, which):
    r=least_squares(resid,np.zeros(len(which)),args=(which,)) if which else None
    free=r.x if which else []
    res=resid(free,which).reshape(-1,4)
    ang=np.degrees(np.arccos(np.clip(1-np.sum((res[:,:3]*math.pi/180)**2,1)/2,-1,1)))
    pr={NAMES[i]:(round(math.degrees(v),2) if not NAMES[i].startswith('mount_d') and NAMES[i]!='gain_j3' else round(v*1000,1) if NAMES[i].startswith('mount_d') else round(v*100,1)) for i,v in zip(which,free)}
    print(f"{label:28s} 법선 RMS {np.sqrt(np.mean(ang**2)):.2f}° 최대 {ang.max():.2f}° | 높이 RMS {np.sqrt(np.mean((res[:,3]*10)**2)):.1f} mm | {pr}")
    return free
print('자세(관절1~4), 측정 수, inlier, 깊이 높이, TF 높이')
for d in data:
    print(' ',d['key'],d['cnt'],round(d['inl'],2),round(d['h'],3),round(predict(np.zeros(len(NAMES)),d)[1],3))
show('TF 그대로',[])
show('장착 회전',[0,1])
show('장착 회전+위치',[0,1,2,3])
show('장착+차체 기울기',[0,1,2,3,7,8])
show('장착+관절영점',[0,1,2,3,4,5,6])
show('장착+관절영점+기울기',[0,1,2,3,4,5,6,7,8])
show('장착+관절영점+기울기+j3배율',[0,1,2,3,4,5,6,7,8,9])
show('관절영점+기울기(장착 없음)',[4,5,6,7,8])
print()
print('줄자 vs 깊이 vs TF (같은 자세 묶음):')
pose_q={'home':(-0.658,1.663,1.454,0.004),'j2m':(-0.855,1.68,1.46,0.004),'j1p':(-0.658,1.68,1.46,0.30),'j1m':(-0.658,1.68,1.46,-0.29),'j3m':(-0.658,1.46,1.47,0.0),'j4p':(-0.658,1.67,1.66,0.0),'j4m':(-0.658,1.67,1.26,0.0),'j2p':(-0.45,1.67,1.46,0.0)}
for k,t in tape.items():
    j2,j3,j4,j1=pose_q[k]
    best=min(data,key=lambda d:abs(d['q']['joint2']-j2)+abs(d['q']['joint3']-j3)+abs(d['q']['joint4']-j4)+abs(d['q']['joint1']-j1))
    print(f"  {k:5s} 줄자 {t:.3f} 깊이 {best['h']:.3f} TF {predict(np.zeros(len(NAMES)),best)[1]:.3f}")
print()
which=[0,1,2,3]
full=least_squares(resid,np.zeros(4),args=(which,)).x
# leave-one-pose-out (pose = rounded joint key without joint1 noise) / 자세 하나 빼고 맞춘 뒤 그 자세 예측
allD=list(data); keys=sorted({(round(d['q']['joint1'],1),round(d['q']['joint2'],1),round(d['q']['joint3'],1),round(d['q']['joint4'],1)) for d in allD})
errs=[]
for k in keys:
    test=[d for d in allD if (round(d['q']['joint1'],1),round(d['q']['joint2'],1),round(d['q']['joint3'],1),round(d['q']['joint4'],1))==k]
    data[:]=[d for d in allD if d not in test]
    fr=least_squares(resid,np.zeros(4),args=(which,)).x
    data[:]=test
    r=resid(fr,which).reshape(-1,4)
    ang=np.degrees(np.sqrt(np.sum((r[:,:3]*math.pi/180)**2,1)))
    errs.append((k,ang.mean(),np.abs(r[:,3]*10).mean()))
data[:]=allD
for k,a,h in errs: print(f"  빼고 예측 {k}: 법선 {a:.2f}°, 높이 {h:.1f} mm")
# URDF origin update / URDF 값
def rpy_of(Rm):
    return math.atan2(Rm[2,1],Rm[2,2]), math.asin(-Rm[2,0]), math.atan2(Rm[1,0],Rm[0,0])
def rpyR(r,p,yw): return R('z',yw)@R('y',p)@R('x',r)
O=np.eye(4); O[:3,:3]=rpyR(0,math.pi/2,-math.pi/2); O[:3,3]=[0,0,-0.024475]
P=dict(zip(NAMES,np.r_[full,np.zeros(len(NAMES)-4)]))
M=np.eye(4); M[:3,:3]=R('y',P['mount_pitch'])@R('x',P['mount_roll']); M[:3,3]=[P['mount_dx'],0,P['mount_dz']]
N=O@M
print('full fit', {NAMES[i]:round(float(v),5) for i,v in enumerate(full)})
print('new origin xyz', N[:3,3].round(5), 'rpy', np.round(rpy_of(N[:3,:3]),5), 'check', np.allclose(rpyR(*rpy_of(N[:3,:3])),N[:3,:3]))
