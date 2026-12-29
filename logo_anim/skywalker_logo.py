#!/usr/bin/env python3
"""Reusable transparent animated SKYWALKER watermark for videos of any length or resolution."""
from __future__ import annotations
import argparse, json, math, os, subprocess
from pathlib import Path
from fractions import Fraction
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FPS = 60
CYCLE = 258 / FPS  # 4.30 seconds; 258 frames
W, H = 1280, 400
FW, FH = 2160, 2400
STYLES = {
    1: "01_cursor_wipe",
    2: "02_shine_glow",
    3: "03_slide_typewriter",
    4: "04_lightsaber",
}
cv2.setNumThreads(1)

def clamp(v):
    return max(0.0, min(1.0, float(v)))

def prog(t, a, b):
    return clamp((t-a)/(b-a))

def smooth(v):
    v = clamp(v)
    return v*v*(3-2*v)

def sine(v):
    return (1-math.cos(math.pi*clamp(v)))/2

def out3(v):
    return 1-(1-clamp(v))**3

def inn3(v):
    return clamp(v)**3

YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
CENTER_X, CENTER_Y = W/2, H/2
# Global placement: bottom-center, matching the reference creator mark.
DEFAULT_X = 440
DEFAULT_Y = 1826  # canvas center -> (1080, 2027)

def blur(a, s):
    if s <= 0.05:
        return a
    if s >= 8:
        small=cv2.resize(a,(W//4,H//4),interpolation=cv2.INTER_AREA)
        small=cv2.GaussianBlur(small,(0,0),float(s)/4,borderType=cv2.BORDER_CONSTANT)
        return cv2.resize(small,(W,H),interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(a, (0, 0), float(s), borderType=cv2.BORDER_CONSTANT)

def shift(a, dx=0.0, dy=0.0):
    if abs(dx) < 1e-5 and abs(dy) < 1e-5:
        return a
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(a, m, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT)

def scale_mask(a, s):
    if abs(s-1) < 1e-5:
        return a
    m = cv2.getRotationMatrix2D((CENTER_X, CENTER_Y), 0, s)
    return cv2.warpAffine(a, m, (W,H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT)

class Layer:
    def __init__(self):
        self.p = np.zeros((H,W,4), np.float32)

    def add(self, mask, color=(255,255,255), opacity=1.0):
        if opacity <= 0:
            return
        a = np.clip(mask*opacity, 0, 1).astype(np.float32)
        self.p[...,:3] *= (1-a)[...,None]
        if np.isscalar(color) or len(np.shape(color)) == 1:
            self.p[...,:3] += a[...,None]*np.asarray(color,np.float32)
        else:
            self.p[...,:3] += a[...,None]*color
        self.p[...,3] = a + self.p[...,3]*(1-a)

    def rgba(self, opacity=1.0):
        a = self.p[...,3]
        rgb = self.p[...,:3] / np.maximum(a[...,None], 1e-6)
        out = np.empty((H,W,4),np.uint8)
        out[...,:3] = np.clip(rgb+0.5,0,255).astype(np.uint8)
        out[...,3] = np.clip(a*opacity*255+0.5,0,255).astype(np.uint8)
        out[out[...,3]==0,:3] = 0
        return out

def font(name, size):
    local = HERE / "assets" / Path(name).name
    path = local if local.exists() else Path("/usr/share/fonts/truetype/sand-box/google") / name
    return ImageFont.truetype(str(path), size)

def tracked(text, fnt, spacing, center, baseline_center=True):
    # Render at 2x for clean antialiasing.
    size = fnt.size
    ff = ImageFont.truetype(fnt.path, size*2)
    widths = [ff.getlength(c) for c in text]
    total = sum(widths)+spacing*2*(len(text)-1)
    im = Image.new("L",(W*2,H*2))
    d = ImageDraw.Draw(im)
    x = center[0]*2-total/2
    for c,ww in zip(text,widths):
        d.text((x,center[1]*2),c,font=ff,fill=255,anchor="lm")
        x += ww+spacing*2
    return np.asarray(im.resize((W,H),Image.Resampling.LANCZOS),np.float32)/255

class Logo:
    def __init__(self):
        src = Image.open(HERE/"assets"/"sky_mark.png").convert("RGBA")
        arr = np.asarray(src,np.float32)
        # Separate the original white Cinzel lettering from its faint dark shadow.
        lum = arr[...,:3].mean(axis=2)/255
        fill = np.clip((arr[...,3]/255)*lum,0,1)
        # Original peak contribution is about 0.35. Restore full opacity for an
        # intermittent animated mark, matching the visibility of the reference.
        peak = float(np.percentile(fill[fill>0.1],95))
        fill = np.clip((fill/peak-0.04)/0.96,0,1)
        im = Image.fromarray(np.uint8(fill*255+0.5))
        box = im.point(lambda v: 255 if v>35 else 0).getbbox()
        # Expand slightly to retain antialiased edges.
        box = (max(0,box[0]-2),max(0,box[1]-2),min(im.width,box[2]+2),min(im.height,box[3]+2))
        crop = im.crop(box)
        target_w = 620
        target_h = round(crop.height*target_w/crop.width)
        crop = crop.resize((target_w,target_h),Image.Resampling.LANCZOS)
        self.left = round(CENTER_X-target_w/2)
        self.top = round(CENTER_Y-target_h/2)
        self.right = self.left+target_w
        self.bottom = self.top+target_h
        full = Image.new("L",(W,H))
        full.paste(crop,(self.left,self.top))
        self.mask = np.asarray(full,np.float32)/255
        self.scale = target_w/(box[2]-box[0])
        self.src_box = box

        binary = (self.mask>=0.5).astype(np.uint8)
        inside = cv2.distanceTransform(binary,cv2.DIST_L2,cv2.DIST_MASK_PRECISE)
        # Crisp inner contour derived from the actual logo.
        inner = np.clip((inside-2.5)/1.2,0,1)
        self.outline = np.clip(self.mask-inner*self.mask,0,1)

        # Nine individual letters from the original artwork.
        segments=[]
        cols=np.any(self.mask>0.35,axis=0)
        start=None
        for x,v in enumerate(list(cols)+[False]):
            if v and start is None: start=x
            if not v and start is not None:
                segments.append([start,x]); start=None
        if len(segments)!=9:
            raise RuntimeError(f"Expected 9 separate logo letters, got {len(segments)}")
        cuts=[0]+[(segments[i][1]+segments[i+1][0])//2 for i in range(8)]+[W]
        self.letters=[]
        for i in range(9):
            m=np.zeros_like(self.mask)
            m[:,cuts[i]:cuts[i+1]]=self.mask[:,cuts[i]:cuts[i+1]]
            self.letters.append(m)

        self.credit=tracked("MADE BY",font("Chakra Petch/ChakraPetch-MediumItalic.ttf",27),7,
                            (CENTER_X,CENTER_Y-68))
        self.ghost=self.mask

    def base(self, layer, mask, color=(255,255,255), glow=(220,235,255),
             glow_strength=.32, opacity=1):
        if opacity<=0 or not np.any(mask):
            return
        layer.add(blur(shift(mask,0,3),7),(0,0,0),.48*opacity)
        layer.add(blur(mask,13),glow,glow_strength*opacity)
        layer.add(blur(mask,4),glow,glow_strength*.45*opacity)
        layer.add(mask,color,opacity)

def left_of(x, feather=3):
    return np.clip((x-XX)/feather+.5,0,1)

def cursor(layer, x, height=136, opacity=1, velocity=0, color=(255,255,255)):
    if opacity<=0 or height<=0:
        return
    # Antialiased vertical capsule, with directional blur proportional to speed.
    width=13
    extra=min(abs(velocity)*.10,8)
    halfw=(width+extra)/2
    cy=CENTER_Y-3
    # Build a rectangular bar with rounded ends.
    qx=np.abs(XX-x)-(halfw-3)
    qy=np.abs(YY-cy)-(height/2-3)
    outside=np.sqrt(np.maximum(qx,0)**2+np.maximum(qy,0)**2)
    inside=np.minimum(np.maximum(qx,qy),0)
    sdf=outside+inside-3
    m=np.clip(.5-sdf,0,1).astype(np.float32)
    layer.add(blur(m,12),(0,0,0),.20*opacity)
    layer.add(blur(m,10),color,.43*opacity)
    layer.add(m,color,opacity*(width+4)/(width+extra+4))

def sparkle(layer,x,y,strength,size=32,color=(255,255,255)):
    if strength<=0: return
    dx=np.abs(XX-x); dy=np.abs(YY-y)
    horizontal=np.exp(-dy/1.5)*np.maximum(0,1-dx/size)**1.7
    vertical=np.exp(-dx/1.5)*np.maximum(0,1-dy/(size*1.35))**1.7
    core=np.exp(-(dx*dx+dy*dy)/(2*5.0**2))
    m=np.clip(horizontal+vertical+core,0,1)*strength
    layer.add(blur(m.astype(np.float32),8),color,.45)
    layer.add(m.astype(np.float32),color)

class Renderer:
    def __init__(self):
        self.logo=Logo()

    def frame(self,style,t):
        if t<0 or t>=CYCLE:
            return np.zeros((H,W,4),np.uint8)
        return getattr(self,f"style{style}")(t)

    def cursor_x(self,t):
        l=self.logo
        a=l.left-120
        b=l.right+120
        if t<.40: return a
        if t<1.57: return a+(b-a)*sine(prog(t,.40,1.57))
        if t<2.65: return b+(a-b)*sine(prog(t,1.57,2.65))
        if t<3.68: return a+(b-a)*sine(prog(t,2.65,3.68))
        return b

    def style1(self,t):
        l=self.logo; c=Layer()
        x=self.cursor_x(t)
        v=(self.cursor_x(t+1/120)-self.cursor_x(t-1/120))*60
        reveal=left_of(x)
        if t<1.57:
            fill=l.mask*reveal
            outline=np.zeros_like(fill)
            credit=np.zeros_like(fill)
        elif t<2.65:
            fill=l.mask*reveal
            outline=l.outline*(1-reveal)
            credit=l.credit*(1-reveal)
        else:
            fill=np.zeros_like(l.mask)
            outline=l.outline*(1-reveal)
            credit=l.credit*(1-reveal)
        l.base(c,fill,glow_strength=.30)
        l.base(c,outline,glow_strength=.23,opacity=.95)
        l.base(c,credit,glow_strength=.20,opacity=.95)
        grow=out3(prog(t,0,.32))
        shrink=1-smooth(prog(t,3.68,CYCLE-.015))
        opacity=smooth(prog(t,0,.10))*smooth(prog(CYCLE-t,0,.12))
        cursor(c,x,height=136*min(grow,shrink),opacity=opacity,velocity=v)
        return c.rgba()

    def style2(self,t):
        l=self.logo;c=Layer()
        enter=out3(prog(t,.05,.80))
        leave=smooth(prog(t,3.65,4.25))
        vis=smooth(prog(t,.05,.55))*(1-leave)
        dy=18*(1-enter)-12*leave
        m=shift(l.mask,0,dy)
        soft=12*(1-enter)+9*leave
        m=blur(m,soft)
        pulse=.5-.5*math.cos(2*math.pi*prog(t,.3,3.9)*2)
        gold=(255,201,112)
        c.add(blur(shift(m,0,3),8),(0,0,0),.55*vis)
        c.add(blur(m,20),gold,(.20+.35*pulse)*vis)
        c.add(blur(m,5),(255,224,163),(.22+.18*pulse)*vis)

        # Brushed champagne gradient across the letter height.
        g=np.clip((YY-l.top)/(l.bottom-l.top),0,1)[...,None]
        top=np.array([255,250,231],np.float32)
        bottom=np.array([222,177,105],np.float32)
        col=top*(1-g)+bottom*g
        shine=np.zeros((H,W),np.float32)
        for a,b in [(0.60,1.85),(2.25,3.45)]:
            if a<=t<=b:
                u=sine(prog(t,a,b))
                pos=(l.left-130)+(l.right-l.left+260)*u
                diagonal=XX+.48*(YY-CENTER_Y)
                shine=np.maximum(shine,np.exp(-((diagonal-pos)/ 38.0)**2))
        col=col*(1-shine[...,None])+255*shine[...,None]
        c.add(m,col,.96*vis)

        # Fine flanking hairlines expand from the center.
        line_p=out3(prog(t,.25,1.05))*(1-leave)
        half=(l.right-l.left)*.5*line_p
        ly=l.bottom+23+dy
        taper=np.clip(1-np.abs(XX-CENTER_X)/max(half,1),0,1)**.65
        line=np.exp(-((YY-ly)/1.25)**2)*taper*(np.abs(XX-CENTER_X)<=half)
        c.add(line.astype(np.float32),gold,.75*vis)

        for end in [1.70,3.30]:
            s=math.sin(math.pi*prog(t,end-.22,end+.32))
            sparkle(c,l.right-5,l.top+5+dy,s*vis,size=35,color=(255,239,202))
        return c.rgba()

    def motion(self,m,prevdx,dx,dy=0):
        # Average subframes to create a directional motion-blur trail.
        result=np.zeros_like(m)
        n=7
        for i in range(n):
            u=i/(n-1)
            off=prevdx+(dx-prevdx)*u
            weight=(.35+.65*u)
            result += shift(m,off,dy)*weight
        result /= sum(.35+.65*i/(n-1) for i in range(n))
        return result

    def style3(self,t):
        l=self.logo;c=Layer()
        blue=(70,190,255)
        start_x=l.left-30
        endpoints=[]
        for lm in l.letters:
            xs=np.where(np.any(lm>.35,axis=0))[0]
            endpoints.append(float(xs[-1]+23))

        type_start=.62
        step=.125
        letters=np.zeros((H,W),np.float32)
        trails=np.zeros((H,W),np.float32)
        count=0
        for i,lm in enumerate(l.letters):
            st=type_start+i*step
            q=prog(t,st,st+.20)
            if q>0:
                count=i+1
                e=out3(q)
                dx=-65*(1-e)
                letter=shift(lm,dx,0)*smooth(prog(t,st,st+.07))
                letters=np.maximum(letters,letter)
                if q<1:
                    prev=-65*(1-out3(prog(t-.045,st,st+.20)))
                    trails=np.maximum(trails,self.motion(lm,prev,dx)*(1-e)*.8)

        # Entrance: a luminous full-width accent slides in from the left.
        p=out3(prog(t,0,.62))
        prevp=out3(prog(t-.065,0,.62))
        travel=150
        accent_dx=-travel*(1-p)
        accent_prev=-travel*(1-prevp)

        # Exit: the entire word accelerates to the right and fades with blur.
        exit_dx=150*inn3(prog(t,3.58,4.26))
        exit_prev=150*inn3(prog(t-.055,3.58,4.26))
        vis=1-smooth(prog(t,3.85,4.26))
        if exit_dx>0:
            trails=self.motion(letters,exit_prev,exit_dx)
            letters=shift(letters,exit_dx,0)

        ly=l.bottom+25
        def accent(dx):
            x0=l.left+dx
            x1=l.right+dx
            horizontal=np.clip(XX-x0+.5,0,1)*np.clip(x1-XX+.5,0,1)
            return (horizontal*np.exp(-((YY-ly)/2.0)**2)).astype(np.float32)

        current_dx=accent_dx if t<3.58 else exit_dx
        line=accent(current_dx)
        line_vis=smooth(prog(t,0,.18))*vis
        if t<.62:
            line_trail=self.motion(accent(0),accent_prev,accent_dx)
            c.add(blur(line_trail,4),blue,.7*line_vis*(1-p))
        elif exit_dx>0:
            c.add(self.motion(accent(0),exit_prev,exit_dx),blue,.45*vis)

        c.add(blur(line,7),blue,.55*line_vis)
        c.add(line,blue,.95*line_vis)

        # Small diamond at the leading end of the entrance accent.
        if t<.95:
            dxpos=l.right+accent_dx
            diamond=np.clip(10-(np.abs(XX-dxpos)+np.abs(YY-ly)),0,1).astype(np.float32)
            dv=smooth(prog(t,0,.15))*(1-smooth(prog(t,.55,.95)))
            c.add(blur(diamond,8),blue,.7*dv)
            c.add(diamond,(220,245,255),dv)

        c.add(blur(shift(letters,0,3),7),(0,0,0),.5*vis)
        c.add(blur(letters,12),blue,.35*vis)
        c.add(trails,blue,.65*vis)
        c.add(letters,(244,250,255),.98*vis)

        # Caret enters just before typing and advances with each character.
        if count==0:
            cx=start_x
        else:
            idx=count-1
            before=start_x if idx==0 else endpoints[idx-1]
            q=out3(prog(t,type_start+idx*step,type_start+idx*step+.12))
            cx=before+(endpoints[idx]-before)*q
        cx+=exit_dx

        blink=1.0
        if 2.0<t<3.4:
            phase=(t-2.0)%.70
            blink=1-.85*(smooth(prog(phase,.28,.36))-smooth(prog(phase,.57,.66)))
        caret_vis=smooth(prog(t,.43,.62))*vis*(1-smooth(prog(t,3.40,3.60)))
        cursor(c,cx,height=91,opacity=caret_vis*blink,color=(100,207,255))
        return c.rgba()

    def style4(self,t):
        l=self.logo;c=Layer()
        blue=(30,145,255)
        fade=smooth(prog(t,0,.18))*(1-smooth(prog(t,4.10,4.28)))
        extend=out3(prog(t,.12,.95))
        retract=1-smooth(prog(t,3.65,4.23))
        length=(l.right-l.left+100)*extend*retract
        half=length/2
        ly=l.bottom+25

        # Lettering emerges symmetrically from the center, rising slightly.
        reveal=smooth(prog(t,.40,1.35))
        hide=smooth(prog(t,3.35,4.02))
        radius=((l.right-l.left)*.57+42)*reveal
        edge=np.clip((radius-np.abs(XX-CENTER_X))/38,0,1).astype(np.float32)
        hide_radius=(l.right-l.left)*.60*(1-hide)
        hide_edge=np.ones((H,W),np.float32) if hide<=0 else np.clip(
            (hide_radius-np.abs(XX-CENTER_X))/38,0,1).astype(np.float32)
        dy=22*(1-out3(prog(t,.40,1.35)))+12*hide
        m=shift(l.mask,0,dy)*edge*hide_edge

        energy=.88+.08*math.sin(t*8.0)+.04*math.sin(t*13.0)
        c.add(blur(m,9),(0,0,0),.5)
        c.add(blur(m,23),blue,.65*energy)
        c.add(blur(m,6),(65,185,255),.55*energy)
        c.add(m,(225,245,255),.98)

        xmask=np.clip(half-np.abs(XX-CENTER_X)+1,0,1).astype(np.float32)
        if half>1:
            # Taper the ends into rounded saber tips.
            dist=np.maximum(np.abs(XX-CENTER_X)-max(0,half-4),0)
            sdf=np.sqrt(dist**2+(YY-ly)**2)
            core=np.exp(-(sdf/3.1)**2).astype(np.float32)
            core[np.abs(XX-CENTER_X)>half+5]=0
            c.add(blur(core,23),blue,.85*fade*energy)
            c.add(blur(core,9),(20,155,255),.95*fade)
            c.add(blur(core,3),(70,195,255),.9*fade)
            c.add(core,(235,250,255),fade)

        # Small light sparks rise from the underline during the reveal.
        rng=np.random.default_rng(19)
        for i in range(16):
            origin=float(rng.uniform(l.left+15,l.right-15))
            birth=float(rng.uniform(.30,1.25))
            life=float(rng.uniform(.65,1.25))
            vx=float(rng.uniform(-25,25))
            vy=float(rng.uniform(55,115))
            q=(t-birth)/life
            if 0<q<1:
                px=origin+vx*q
                py=ly-vy*q
                strength=math.sin(math.pi*q)*.8
                # Local patch avoids expensive full-frame computation.
                x0=max(0,int(px)-12);x1=min(W,int(px)+13)
                y0=max(0,int(py)-12);y1=min(H,int(py)+13)
                patch=np.exp(-((XX[y0:y1,x0:x1]-px)**2+(YY[y0:y1,x0:x1]-py)**2)/(2*1.8**2))*strength
                a=patch[...,None]
                dst=c.p[y0:y1,x0:x1]
                dst[...,:3]=dst[...,:3]*(1-a)+np.array([125,215,255],np.float32)*a
                dst[...,3]=patch+dst[...,3]*(1-patch)
        return c.rgba()


def probe_duration(path):
    p=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                      "-of","default=nw=1:nk=1",str(Path(path).resolve())],
                     check=True,capture_output=True,text=True)
    return float(p.stdout.strip())

def schedule(duration):
    """Three appearances: near start, centered in middle, and before the end."""
    duration=float(duration)
    if duration < 3*CYCLE+.4:
        raise ValueError(f"Video must be at least {3*CYCLE+.4:.2f}s for three appearances.")
    end_gap=min(4.19,duration*(4.19/50.516667))
    starts=[.18,duration*(22.82/50.516667),duration-CYCLE-end_gap]
    if (starts[1] < starts[0]+CYCLE+.1 or
        starts[2] < starts[1]+CYCLE+.1):
        starts=[.18,(duration-CYCLE)/2,duration-CYCLE-.2]
    starts=[round(s*FPS)/FPS for s in starts]
    if not (starts[0]+CYCLE<=starts[1] and starts[1]+CYCLE<=starts[2]):
        raise ValueError("Appearance windows overlap.")
    return starts

def demo_schedule():
    # Two complete, normal-speed cycles fit into a ten-second sample.
    return [round(.18*FPS)/FPS,round(5.35*FPS)/FPS]

def get_placement(r,name):
    if name=="reference":
        return DEFAULT_X,DEFAULT_Y
    if name=="bottom-left":
        # The left 200 px of the transparent canvas are cropped in composite().
        return 100,1980
    raise ValueError(name)

def run(cmd):
    subprocess.run([str(x) for x in cmd],check=True)

def make_overlay(style,dest,r=None):
    r=r or Renderer()
    dest=Path(dest).resolve()
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_name(dest.stem+".tmp"+dest.suffix)
    cmd=["ffmpeg","-y","-v","error","-f","rawvideo","-pix_fmt","rgba",
         "-s",f"{W}x{H}","-r",str(FPS),"-i","-",
         "-an","-c:v","qtrle","-pix_fmt","argb",str(tmp)]
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    bounds=[W,H,-1,-1]
    try:
        for i in range(round(CYCLE*FPS)):
            f=r.frame(style,i/FPS)
            ys,xs=np.where(f[...,3]>2)
            if len(xs):
                bounds=[min(bounds[0],int(xs.min())),min(bounds[1],int(ys.min())),
                        max(bounds[2],int(xs.max())),max(bounds[3],int(ys.max()))]
            p.stdin.write(f.tobytes())
        p.stdin.close()
        if p.wait()!=0:
            raise RuntimeError("Overlay encoding failed")
        os.replace(tmp,dest)
    except BaseException:
        p.kill()
        p.wait()
        raise
    if bounds[0]<20 or bounds[1]<20 or bounds[2]>W-21 or bounds[3]>H-21:
        raise RuntimeError(f"Animation too close to overlay edge: {bounds}")
    return bounds

def composite(background,overlay,dest,style,demo=False,position="reference",
              start=0.0,duration=None,r=None):
    r=r or Renderer()
    dynamic=[]  # legacy path keeps its fixed placement
    background=Path(background).resolve()
    overlay=Path(overlay).resolve()
    dest=Path(dest).resolve()
    dur=float(duration) if duration is not None else probe_duration(background)-start
    times=demo_schedule() if demo else schedule(dur)
    x,y=get_placement(r,position)
    cmd=["ffmpeg","-y","-v","error","-threads","4"]
    if start:
        cmd += ["-ss",f"{start:.6f}"]
    cmd += ["-i",str(background),"-i",str(overlay)]
    n=len(times)
    filters=[]
    filters.append("[0:v]setpts=PTS-STARTPTS,format=yuv420p[base]")
    prefix="[1:v]format=rgba,"
    if position=="bottom-left":
        prefix+=f"crop={W-150}:{H}:150:0,"
    filters.append(prefix+"split="+str(n)+"".join(f"[s{i}]" for i in range(n)))
    for i,t in enumerate(times):
        filters.append(f"[s{i}]setpts=PTS-STARTPTS+{t:.9f}/TB[o{i}]")
        prev="base" if i==0 else f"v{i-1}"
        out="vfinal" if i==n-1 else f"v{i}"
        yexpr = str(y)
        for pos in reversed(dynamic):
            if pos["t1"] >= t and pos["t0"] <= t + CYCLE:
                yexpr = f"if(between(t,{pos['t0']:.4f},{pos['t1']:.4f}),{pos['y']},{yexpr})"
        filters.append(
            f"[{prev}][o{i}]overlay=x={x}:y='{yexpr}':eval=frame:eof_action=pass:repeatlast=0:"
            f"format=yuv420:enable='gte(t,{t:.9f})*lt(t,{t+CYCLE:.9f})'[{out}]")
    filters.append("[vfinal]format=yuv420p[vout]")
    cmd += ["-filter_complex_threads","2","-filter_complex",";".join(filters),
            "-map","[vout]","-map","0:a?","-t",f"{dur:.6f}",
            "-r",str(FPS),"-c:v","libx264","-preset","fast","-crf","19",
            "-threads","4","-pix_fmt","yuv420p",
            "-c:a","aac","-b:a","192k","-movflags","+faststart",str(dest)]
    run(cmd)
    return {"output":str(dest),"duration":dur,"appearances":times,"overlay_xy":[x,y]}


# Selected Style 1 defaults (v2). Both appearances are bottom-center inside the movie window.
V2_OVERLAY = HERE / "01_cursor_wipe_v2_alpha.mov"
V2_CROP = (160, 88, 1120, 312)
V2_SIZE = (788, 184)       # approximately 82% of the original sample
V2_CURSOR_GAP = 80         # shorter travel keeps the cursor inside the corner
V2_END_GAP = 0.30


class SelectedRenderer(Renderer):
    def cursor_x(self, t):
        l = self.logo
        a = l.left - V2_CURSOR_GAP
        b = l.right + V2_CURSOR_GAP
        if t < .40:
            return a
        if t < 1.57:
            return a + (b-a) * sine(prog(t, .40, 1.57))
        if t < 2.65:
            return b + (a-b) * sine(prog(t, 1.57, 2.65))
        if t < 3.68:
            return a + (b-a) * sine(prog(t, 2.65, 3.68))
        return b


def resize_rgba(im, size):
    # Resize with premultiplied alpha to avoid dark edges around transparency.
    return im.convert("RGBa").resize(size, Image.Resampling.LANCZOS).convert("RGBA")


def selected_frame(r, t):
    im = Image.fromarray(r.frame(1, t))
    return np.asarray(resize_rgba(im.crop(V2_CROP), V2_SIZE))


def make_selected_overlay(dest=V2_OVERLAY):
    dest = Path(dest).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + ".tmp" + dest.suffix)
    r = SelectedRenderer()
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba",
           "-s", f"{V2_SIZE[0]}x{V2_SIZE[1]}", "-r", str(FPS), "-i", "-",
           "-an", "-c:v", "qtrle", "-pix_fmt", "argb", str(tmp)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    union = np.zeros((V2_SIZE[1], V2_SIZE[0]), np.uint8)
    try:
        for i in range(round(CYCLE * FPS)):
            f = selected_frame(r, i / FPS)
            union = np.maximum(union, f[..., 3])
            p.stdin.write(f.tobytes())
        p.stdin.close()
        if p.wait() != 0:
            raise RuntimeError("Selected overlay encoding failed")
        ys, xs = np.where(union > 0)
        bounds = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        if bounds[0] == 0 or bounds[1] == 0 or bounds[2] == V2_SIZE[0] or bounds[3] == V2_SIZE[1]:
            raise RuntimeError(f"Animation touches overlay boundary: {bounds}")
        os.replace(tmp, dest)
        mask = Image.fromarray(np.uint8(np.clip(r.logo.mask, 0, 1)*255+0.5))
        text_mask = resize_rgba(
            Image.merge("RGBA", (mask, mask, mask, mask)).crop(V2_CROP), V2_SIZE
        ).getchannel("A")
        text_box = text_mask.point(lambda v: 255 if v > 40 else 0).getbbox()
        meta = {"size": list(V2_SIZE), "animation_bounds": bounds,
                "text_bounds": list(text_box), "scale_from_sample": 0.82}
        dest.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n")
        return meta
    except BaseException:
        if p.poll() is None:
            p.kill()
        p.wait()
        raise


def video_info(path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams",
         "-show_format", "-of", "json", str(Path(path).resolve())],
        check=True, capture_output=True, text=True)
    data = json.loads(p.stdout)
    if not data.get("streams"):
        raise ValueError("Input has no video stream.")
    v = data["streams"][0]
    width, height = int(v["width"]), int(v["height"])
    rotation = 0
    for side in v.get("side_data_list", []):
        if "rotation" in side:
            rotation = int(round(float(side["rotation"])))
    if not rotation:
        rotation = int(round(float(v.get("tags", {}).get("rotate", 0))))
    if abs(rotation) % 180 == 90:
        width, height = height, width

    def number(value):
        try:
            n = float(value)
            return n if math.isfinite(n) and n > 0 else None
        except (TypeError, ValueError):
            return None

    duration = number(v.get("duration"))
    if duration is None:
        try:
            duration = number(float(v.get("duration_ts")) * Fraction(v["time_base"]))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            pass
    if duration is None:
        duration = number(data.get("format", {}).get("duration"))
    if duration is None:
        raise ValueError("Could not determine video duration.")
    return {"width": width, "height": height, "duration": duration,
            "fps": v.get("avg_frame_rate") or v.get("r_frame_rate") or "60/1"}


def selected_schedule(duration):
    """Two full bottom-center cycles: start at 4 s and 10 s before the end."""
    duration = float(duration)
    minimum = 2 * CYCLE
    if duration + 1e-9 < minimum:
        raise ValueError(f"Video is {duration:.2f}s; two full appearances need at least {minimum:.2f}s.")
    first = 4.0
    last = duration - 10.0
    if last < CYCLE:
        # Fallback only for very short videos that cannot fit the normal offsets.
        gap = min(.1, duration - 2 * CYCLE)
        first = 0.0
        last = duration - CYCLE
        if duration >= 2 * CYCLE + 2 * gap:
            last -= gap
        return [first, last]
    if first + CYCLE > last + 1e-9:
        gap = min(.1, last - CYCLE)
        first = max(0.0, math.floor((last - CYCLE - gap) * FPS + 1e-6) / FPS)
    if first < 0 or first + CYCLE > last + 1e-9 or last + CYCLE > duration + 1e-9:
        raise ValueError("Video is too short for two separate full appearances.")
    return [first, last]


LOGO_SCALE_FROM_V2 = 0.75   # 25% smaller than the previous 82% logo
SUBTITLE_RESERVED_TOP = 1288  # highest subtitle extent, including glow, on the 2160x2160 canvas
ONE_LINE_SUBTITLE_TOP = 1453
LOGO_SUBTITLE_GAP = 20
import sys as _sys
_engine_dir = str(HERE.parent / "clone_engine")
if _engine_dir not in _sys.path:
    _sys.path.insert(0, _engine_dir)
try:
    from template_skywalker import LOGO_DEFAULT_SUBTITLE_TOP as ONE_LINE_SUBTITLE_TOP
    from template_skywalker import LOGO_SUBTITLE_GAP
except ImportError:
    pass
# Visible bottom of the Style 1 cursor (alpha >= 30) in the 788x184 overlay.
LOGO_VISIBLE_BOTTOM = 151

def selected_layout(width, height, window_top=None, window_bottom=None, subtitle_bottom=None,
                    subtitle_top=None):
    """Center both appearances at a fixed spot just above the subtitles, within the movie window."""
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise ValueError("Invalid video dimensions.")
    scale = min(width / FW, height / 1200.0)
    ow = max(2, int(round(V2_SIZE[0] * LOGO_SCALE_FROM_V2 * scale / 2)) * 2)
    oh = max(2, int(round(V2_SIZE[1] * LOGO_SCALE_FROM_V2 * scale / 2)) * 2)
    if ow > width or oh > height:
        raise ValueError("Video dimensions are too small for the logo.")

    if (width, height) == (2160, 2400):
        # Legacy Aladdin portrait layout.
        defaults = (0, 2400, 1720)
    elif width == height:
        defaults = (600 * height / 2160, 1560 * height / 2160, 1510 * height / 2160)
    else:
        defaults = (0, height, None)

    top = defaults[0] if window_top is None else float(window_top)
    bottom = defaults[1] if window_bottom is None else float(window_bottom)
    sub = defaults[2] if subtitle_bottom is None else float(subtitle_bottom)
    if not (0 <= top < bottom <= height):
        raise ValueError("Movie window must lie inside the video frame.")

    meta_path = V2_OVERLAY.with_suffix(".json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {
        "animation_bounds": [42, 8, 746, 169], "text_bounds": [143, 66, 644, 117]}
    ab = meta["animation_bounds"]
    tb = meta["text_bounds"]
    sx, sy = ow / V2_SIZE[0], oh / V2_SIZE[1]
    x = int(round(width / 2 - (tb[0] + tb[2]) / 2 * sx))
    gap = max(1, int(round(18 * scale)))

    if subtitle_top is not None:
        stop = float(subtitle_top)
    elif (width, height) == (2160, 2400) and subtitle_bottom is None:
        stop = 1540.0
    else:
        # Reserve space for the tallest normal two-line subtitle block.
        base_bottom = float(sub) if sub is not None else bottom - 50 * scale
        stop = base_bottom - 218 * scale
        if width == height and subtitle_bottom is None:
            stop = SUBTITLE_RESERVED_TOP * height / 2160

    close_default = (width == height and subtitle_top is None and subtitle_bottom is None)
    if close_default:
        # Plain 1-line subtitle effect (incl. glow) starts ~7 px above its text top.
        stop = (ONE_LINE_SUBTITLE_TOP - 7) * height / 2160
        y = int(math.floor(stop - LOGO_SUBTITLE_GAP * height / 2160 - ab[3] * sy))
    else:
        y = int(math.floor(stop - gap - ab[3] * sy))
    anim_top = y + ab[1] * sy
    anim_bottom = y + ab[3] * sy
    if (anim_top < top or anim_bottom > bottom or
            x + ab[0] * sx < 0 or x + ab[2] * sx > width):
        raise ValueError("Logo animation does not fit inside the movie window above the subtitles.")
    if anim_bottom > stop:
        raise ValueError("Logo would overlap the subtitles.")
    return {"width": ow, "height": oh, "scale": scale,
            "center": [x, y], "window": [top, bottom], "subtitle_bottom": sub,
            "subtitle_top": stop}


def find_subtitle_file(background):
    """Find the subtitle JSON belonging to a clean render through project configs."""
    background = Path(background).resolve()
    work = HERE.parent / "work"
    if not work.is_dir():
        return None
    for cfg_path in sorted(work.glob("*/project.json")):
        try:
            cfg = json.loads(cfg_path.read_text())
            if cfg.get("out") and Path(cfg["out"]).resolve() == background:
                p = Path(cfg.get("work_dir", cfg_path.parent)) / "subtitles.json"
                if p.is_file():
                    return p
        except (OSError, ValueError, TypeError):
            continue
    return None


def dynamic_subtitle_positions(layout, width, height, blocks, start=0.0, times=None):
    """Place logo 20 px above the active subtitle, moving up for two-line blocks."""
    import sys
    engine_dir = str(HERE.parent / "clone_engine")
    if engine_dir not in sys.path:
        sys.path.insert(0, engine_dir)
    from subtitle_style import render_layer
    positions = []
    sy = layout["height"] / V2_SIZE[1]
    vs = height / 2160.0
    for blk in blocks:
        a, b = float(blk["t0"]) - start, float(blk["t1"]) - start
        if times is not None and not any(b >= t and a <= t + CYCLE for t in times):
            continue
        layer, bb = render_layer(blk["lines"])
        if not bb:
            continue
        # Use the subtitle's full effect extent (stroke + glow + shadow), and the full
        # logo animation extent (cursor included), so nothing touches.
        la = np.asarray(layer.getchannel("A"))
        rows = np.where(la.max(1) > 4)[0]
        eff_top = float(rows.min()) if len(rows) else float(bb[1])
        meta_path = V2_OVERLAY.with_suffix(".json")
        anim_bottom = (json.loads(meta_path.read_text())["animation_bounds"][3]
                       if meta_path.exists() else 169)
        y = int(math.floor((eff_top - LOGO_SUBTITLE_GAP) * vs - anim_bottom * sy))
        positions.append({"t0": a, "t1": b, "y": y, "subtitle_top": bb[1] * vs,
                          "lines": len(blk["lines"]), "text": blk.get("text", "")})
    return positions


def apply_selected(background, dest, start=0.0, duration=None, window_top=None,
                   window_bottom=None, subtitle_bottom=None, subtitle_top=None, subs=None):
    """Apply approved Style 1 to any clean video and return placement metadata."""
    background = Path(background).resolve()
    dest = Path(dest).resolve()
    if background == dest:
        raise ValueError("Input and output must be different files.")
    info = video_info(background)
    start = float(start)
    available = info["duration"] - start
    if start < 0 or available <= 0:
        raise ValueError("Start time is outside the input video.")
    dur = min(float(duration), available) if duration is not None else available
    times = selected_schedule(dur)
    if subtitle_bottom is not None and not (0 <= float(subtitle_bottom) <= info["height"]):
        raise ValueError("Subtitle bottom must lie inside the video frame.")
    blocks = None
    if subtitle_top is None:
        if subs is None and subtitle_bottom is None and info["width"] == info["height"]:
            subs = find_subtitle_file(background)
        if subs is not None:
            blocks = json.loads(Path(subs).read_text()) if not isinstance(subs, list) else subs
    layout = selected_layout(info["width"], info["height"], window_top, window_bottom, subtitle_bottom,
                             subtitle_top=subtitle_top)
    if not V2_OVERLAY.exists():
        make_selected_overlay()

    dynamic = []
    if blocks is not None:
        dynamic = dynamic_subtitle_positions(layout, info["width"], info["height"], blocks, start, times)

    ow, oh = layout["width"], layout["height"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + ".tmp" + dest.suffix)
    cmd = ["ffmpeg", "-y", "-v", "error", "-threads", "4"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    cmd += ["-i", str(background), "-i", str(V2_OVERLAY)]

    filters = [
        "[0:v]setpts=PTS-STARTPTS,format=yuv420p[base]",
        f"[1:v]format=rgba,scale={ow}:{oh}:flags=lanczos,split=2[s0][s1]"
    ]
    for i, (t, side) in enumerate(zip(times, ["center", "center"])):
        x, y = layout[side]
        filters.append(f"[s{i}]setpts=PTS-STARTPTS+{t:.9f}/TB[o{i}]")
        prev = "base" if i == 0 else f"v{i-1}"
        out = "vfinal" if i == 1 else f"v{i}"
        # Default: sit just above a plain 1-line subtitle. While a taller subtitle
        # (keyword 1-line or any 2-line block) is on screen, move up to keep the gap.
        yexpr = str(y)
        for pos in reversed(dynamic):
            if pos["t1"] >= t and pos["t0"] <= t + CYCLE:
                yy = min(int(pos["y"]), int(y))
                yexpr = f"if(between(t,{pos['t0']:.4f},{pos['t1']:.4f}),{yy},{yexpr})"
        filters.append(
            f"[{prev}][o{i}]overlay=x={x}:y='{yexpr}':eval=frame:eof_action=pass:repeatlast=0:"
            f"format=yuv420:enable='gte(t,{t:.9f})*lt(t,{t+CYCLE:.9f})'[{out}]")
    filters.append("[vfinal]format=yuv420p[vout]")
    cmd += [
        "-filter_complex_threads", "2", "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "0:a?", "-t", f"{dur:.6f}",
        "-fps_mode", "passthrough",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-maxrate", "8500k", "-bufsize", "17000k", "-level", "5.2", "-profile:v", "high",
        "-threads", "6", "-pix_fmt", "yuv420p", "-c:a", "copy",
        "-movflags", "+faststart", str(tmp)
    ]
    try:
        run(cmd)
        os.replace(tmp, dest)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise

    result = {
        "output": str(dest), "resolution": [info["width"], info["height"]],
        "duration": dur, "movie_window_y": layout["window"],
        "subtitle_bottom": layout["subtitle_bottom"], "overlay_width": ow, "overlay_height": oh,
        "subtitle_positions": dynamic,
        "appearances": [
            {"side": side, "start": round(t, 6), "end": round(t+CYCLE, 6),
             "overlay_xy": layout[side]}
            for t, side in zip(times, ["center", "center"])
        ]
    }
    meta_path = V2_OVERLAY.with_suffix(".json")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        for app in result["appearances"]:
            x, y = app["overlay_xy"]
            for key in ["text_bounds", "animation_bounds"]:
                box = meta[key]
                app[key] = [
                    round(x + box[0]*ow/V2_SIZE[0]),
                    round(y + box[1]*oh/V2_SIZE[1]),
                    round(x + box[2]*ow/V2_SIZE[0]),
                    round(y + box[3]*oh/V2_SIZE[1])
                ]
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="command",required=True)
    g=sub.add_parser("overlay",help="Generate a transparent single-cycle overlay")
    g.add_argument("--style",type=int,choices=STYLES,default=1)
    g.add_argument("--output",type=Path)
    a=sub.add_parser("apply",help="Apply animation to a video")
    a.add_argument("input",type=Path)
    a.add_argument("output",type=Path)
    a.add_argument("--style",type=int,choices=STYLES,default=1)
    a.add_argument("--position",choices=["auto","reference","bottom-left"],default="auto",
                   help="auto: Style 1 bottom-center twice; other styles retain original samples")
    a.add_argument("--window-top",type=float,default=None,help="Top of sharp movie window in input pixels")
    a.add_argument("--window-bottom",type=float,default=None,help="Bottom of sharp movie window in input pixels")
    a.add_argument("--subtitle-bottom",type=float,default=None,
                   help="Lowest subtitle pixel including animation and shadow, in input pixels")
    a.add_argument("--subtitle-top",type=float,default=None,
                   help="Highest subtitle pixel; the fixed logo is placed above it")
    a.add_argument("--subs",type=Path,default=None,
                   help="Subtitle JSON; checks that the fixed logo stays above every subtitle block")
    a.add_argument("--demo",action="store_true")
    a.add_argument("--start",type=float,default=0)
    a.add_argument("--duration",type=float)
    args=ap.parse_args()
    if args.command=="overlay" and args.style==1:
        print(json.dumps({"output":str(args.output or V2_OVERLAY),
                          **make_selected_overlay(args.output or V2_OVERLAY)},indent=2))
        return
    if args.command=="apply" and args.style==1 and args.position=="auto":
        try:
            result=apply_selected(args.input,args.output,start=args.start,duration=args.duration,
                                  window_top=args.window_top,window_bottom=args.window_bottom,
                                  subtitle_bottom=args.subtitle_bottom,
                                  subtitle_top=args.subtitle_top,subs=args.subs)
        except ValueError as e:
            ap.error(str(e))
        print(json.dumps(result,indent=2))
        return
    position="reference"
    if args.command=="apply" and args.position!="auto":
        position=args.position
    overlay=HERE/f"{STYLES[args.style]}_alpha.mov"
    r=Renderer()
    if args.command=="overlay":
        dest=args.output or overlay
        print(json.dumps({"output":str(dest),"bounds":make_overlay(args.style,dest,r)}))
    else:
        if args.input.resolve()==args.output.resolve():
            ap.error("Input and output must be different files.")
        probe=subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
             "-show_entries","stream=width,height","-of","json",str(args.input.resolve())],
             check=True,capture_output=True,text=True)
        s=json.loads(probe.stdout)["streams"][0]
        if (s["width"],s["height"])!=(FW,FH):
            ap.error("This template requires a 2160x2400 input video.")
        if not overlay.exists():
            make_overlay(args.style,overlay,r)
        print(json.dumps(composite(args.input,overlay,args.output,args.style,
              demo=args.demo,position=position,start=args.start,
              duration=args.duration,r=r)))

if __name__=="__main__":
    main()
