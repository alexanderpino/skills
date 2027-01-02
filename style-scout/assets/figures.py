"""Starter for a line-up of clothed figures: front, back and black, from one description per person.

Copy this next to board.json, replace the two example people, and run it: python figures.py img/
Coordinates are centimetres: x from the middle of the body, y up from the ground. Draw from back to front, inside to outside.

  sh(points, fill, tex, folds)   closed garment shape; a third value in a point makes a sharp corner: (20, 76, 1)
  mir(half, fill, ...)           the same, but only the right half is given and mirrored
  limb(points, widths, fill)     sleeve or trouser leg
  ln(points, colour, width)      seam, strap, stick; solid=True keeps it in the black version
  head, hand, shoe, clog, cap    small parts. tex: twill cord linen stripe check spot dots lace wood basket
Use s.back to leave out what only shows in front. Writes SVG; with Playwright and Chrome also JPG.
"""
import math
import shutil
import sys
from pathlib import Path

INK = "#1d1a17"
SKIN = "#e2b391"  # vary this per person


class Fig:
    n=0
    def __init__(s,cx,gy,S,sil=False,back=False): s.cx,s.gy,s.S,s.sil,s.back=cx,gy,S,sil,back; s.o=[]; s.defs=[]
    def X(s,p): return (round((s.cx+p[0]*(-1 if s.back else 1))*s.S,1), round((s.gy-p[1])*s.S,1))
    def path(s,pts,closed=True):
        n=len(pts); q=[s.X(p) for p in pts]; c=[len(p)>2 for p in pts]
        d=f"M{q[0][0]} {q[0][1]}"
        for i in range(n if closed else n-1):
            a,b=q[i],q[(i+1)%n]; pa=q[i-1] if closed or i>0 else a; nb=q[(i+2)%n] if closed or i+2<n else b
            t=.17
            c1=a if c[i] else (a[0]+(b[0]-pa[0])*t,a[1]+(b[1]-pa[1])*t); c2=b if c[(i+1)%n] else (b[0]-(nb[0]-a[0])*t,b[1]-(nb[1]-a[1])*t)
            d+=f"C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {b[0]} {b[1]}"
        return d+("Z" if closed else "")
    def sh(s,pts,fill,tex=None,folds=(),w=.55,shade=True):
        d=s.path(pts)
        if s.sil: s.o.append(f'<path d="{d}" fill="#16130f" stroke="#16130f" stroke-width="2"/>'); return
        Fig.n+=1; i=f"c{Fig.n}"
        s.defs.append(f'<clipPath id="{i}"><path d="{d}"/></clipPath>')
        s.o.append(f'<path d="{d}" fill="{fill}"/>')
        if tex: s.o.append(f'<path d="{d}" fill="url(#{tex})"/>')
        if shade: s.o.append(f'<path d="{d}" fill="url(#sh)"/>')
        g="".join(f'<path d="{s.path(f,False)}" fill="none" stroke="#000" stroke-opacity=".3" stroke-width="{.9*s.S:.1f}" stroke-linecap="round"/><path d="{s.path([(x-1.1,y) for x,y,*_ in f],False)}" fill="none" stroke="#fff" stroke-opacity=".13" stroke-width="{.9*s.S:.1f}"/>' for f in folds)
        if g: s.o.append(f'<g clip-path="url(#{i})">{g}</g>')
        s.o.append(f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="{w*s.S:.1f}" stroke-linejoin="round"/>')
    def ln(s,pts,col=INK,w=.5,solid=False,cap="round"):
        if s.sil and not solid: return
        s.o.append(f'<path d="{s.path(pts,False)}" fill="none" stroke="{"#16130f" if s.sil else col}" stroke-width="{w*s.S:.1f}" stroke-linecap="{cap}"/>')
    def dot(s,x,y,r,col,stroke=True,solid=False):
        if s.sil and not solid: return
        a,b=s.X((x,y)); s.o.append(f'<circle cx="{a}" cy="{b}" r="{r*s.S:.1f}" fill="{"#16130f" if s.sil else col}"'+(f' stroke="{INK}" stroke-width="{.25*s.S:.1f}"' if stroke and not s.sil else "")+'/>')
    def mir(s,h,*a,**k): s.sh(h+[(-p[0],*p[1:]) for p in reversed(h)],*a,**k)
    def limb(s,pts,ws,fill,**k):
        L,R=[],[]
        if ws[0]<16 and pts[0][1]>80: # rounded shoulder
            (ax,ay),(bx,by)=pts[0],pts[1]; n=math.hypot(bx-ax,by-ay); cap=(ax-(bx-ax)/n*ws[0]*.38,ay-(by-ay)/n*ws[0]*.38)
        else: cap=None
        for i,(p,w) in enumerate(zip(pts,ws)):
            a=pts[max(i-1,0)]; b=pts[min(i+1,len(pts)-1)]; dx,dy=b[0]-a[0],b[1]-a[1]; n=math.hypot(dx,dy); nx,ny=-dy/n*w/2,dx/n*w/2
            e=("c",) if i==len(pts)-1 or (i==0 and not cap) else ()
            L.append((p[0]+nx,p[1]+ny,*e)); R.append((p[0]-nx,p[1]-ny,*e))
        s.sh(([cap] if cap else [])+L+R[::-1],fill,**k)
    def hand(s,x,y,r=3.6): s.sh([(x-r*.8,y+r),(x+r*.8,y+r),(x+r*.9,y-r*.4),(x+r*.2,y-r*1.4),(x-r*.8,y-r*.8)],SKIN,w=.4)
    def head(s,y,hh,hair,beard=None,tash=False,specs=False,child=False):
        "y=chin, hh=head height"
        w=hh*(.40 if child else .355)
        s.sh([(-w*.55,y+hh*.25,1),(w*.55,y+hh*.25,1),(w*.62,y-hh*.24,1),(-w*.62,y-hh*.24,1)],SKIN,w=.4)
        for k in(-1,1): s.sh([(k*w*.95,y+hh*.52),(k*w*1.22,y+hh*.55),(k*w*1.1,y+hh*.33),(k*w*.93,y+hh*.36)],SKIN,w=.35)
        s.mir([(0,y+hh),(w*.7,y+hh*.92),(w,y+hh*.62),(w*.93,y+hh*.32),(w*.5,y+hh*.05),(0,y)][:-1]+[(0.01,y)],SKIN,w=.45)
        if s.back:
            s.mir([(0,y+hh*1.02),(w*.8,y+hh*.95),(w*1.07,y+hh*.6),(w*.9,y+hh*.28),(w*.4,y+hh*.12)],hair,w=.45,folds=[[(-w*.4,y+hh*.9),(-w*.3,y+hh*.2)],[(w*.3,y+hh*.9),(w*.25,y+hh*.2)]]); return
        e=y+hh*.47
        for k in(-1,1):
            s.dot(k*w*.42,e,hh*.028,INK,False); s.ln([(k*w*.68,e+hh*.1),(k*w*.42,e+hh*.125),(k*w*.2,e+hh*.1)],hair if hair!="#d9b36b" else "#9b7a3d",hh*.022)
            if specs:
                a,b=s.X((k*w*.42,e)); 
                if not s.sil: s.o.append(f'<circle cx="{a}" cy="{b}" r="{hh*.085*s.S:.1f}" fill="none" stroke="#6b5a2c" stroke-width="{.3*s.S:.1f}"/>')
            if not s.sil:
                a,b=s.X((k*w*.58,y+hh*.3)); s.o.append(f'<circle cx="{a}" cy="{b}" r="{hh*.09*s.S:.1f}" fill="#c4604a" opacity=".28"/>')
        s.ln([(0.3,e),(w*.16,y+hh*.31),(-w*.05,y+hh*.29)],"#8a5a41",.35)
        if beard: s.mir([(0,y+hh*.13),(w*.45,y+hh*.24),(w*.95,y+hh*.42),(w*.9,y+hh*.2),(w*.5,y-hh*.1),(0.01,y-hh*.18)],beard,w=.35)
        else: s.ln([(-w*.28,y+hh*.17),(0,y+hh*.145),(w*.28,y+hh*.18)],"#8c3f35",.5)
        if tash: s.mir([(0,y+hh*.26),(w*.35,y+hh*.25),(w*.72,y+hh*.19),(w*.3,y+hh*.17),(0.01,y+hh*.2)],tash,w=.3)
    def cap(s,y,hh,col,peak="#14110f",stiff=False,badge=None,band=None):
        w=hh*.42; b=y+hh*.68
        if stiff:
            s.mir([(0,b+hh*.52),(w*1.25,b+hh*.45),(w*1.32,b+hh*.36),(w*1.02,b+hh*.22)],col,tex="twill")
            s.mir([(0,b+hh*.24),(w*1.03,b+hh*.22),(w*1.03,b+hh*.02),(0.01,b-hh*.01)],band or col)
        else: s.sh([(-w*1.2,b+hh*.13),(-w*1.1,b+hh*.32),(0,b+hh*.42),(w*1.15,b+hh*.36),(w*1.35,b+hh*.15),(w,b),(-w,b)],col,tex="twill",folds=[[(-w*.2,b+hh*.4),(w*.1,b+hh*.1)]])
        if not s.back:
            s.mir([(0,b+hh*.05),(w*1.0,b+hh*.03),(w*.8,b-hh*.1),(0.01,b-hh*.16)],peak,w=.4)
            if badge: s.sh([(-hh*.07,b+hh*.38),(hh*.07,b+hh*.38),(hh*.07,b+hh*.24),(0,b+hh*.19),(-hh*.07,b+hh*.24)],badge,w=.3)
    def clog(s,x,k,l=1): s.sh([(x-5*l,8*l,1),(x+4.6*l,8.2*l),(x+(5+k*2.5)*l,4*l),(x+k*8*l,1.2*l),(x+4*l,0,1),(x-4*l,0,1),(x-(5-k*2.5)*l,3*l)] if k>0 else [(x+5*l,8*l,1),(x-4.6*l,8.2*l),(x-7.5*l,4*l),(x-8*l,1.2*l),(x-4*l,0,1),(x+4*l,0,1),(x+5*l,3*l)],"#d8b06a",tex="wood")
    def shoe(s,x,k,col="#1f1a18",top=12,l=1): s.sh([(x-4.6*l,top,1),(x+4.6*l,top,1),(x+(5+k)*l,5*l),(x+(5+2*k)*l,1,1),(x-(5-2*k)*l,1,1),(x-(5-k)*l,5*l)],col)


def man(s):
    """Example: an adult of 178 cm in a plain coat. Replace."""
    for k in (-1, 1):
        s.shoe(k * 12, k)
        s.limb([(k * 8, 86), (k * 10.5, 50), (k * 12, 11)], [20, 17, 15], "#57534b", tex="cord")
    for k in (-1, 1):
        s.limb([(k * 20, 136), (k * 28, 116), (k * 27, 96)], [13, 12, 9], "#3d4a5c", tex="twill")
        s.hand(k * 27, 90)
    s.mir([(0, 148), (9, 147, 1), (23, 142), (25, 122), (22, 106), (26, 72, 1)], "#3d4a5c", tex="twill", folds=[[(-14, 104), (-17, 76)], [(14, 104), (17, 76)]])
    if not s.back:
        s.ln([(0, 146), (0, 72)], w=.6)
        for y in (136, 124, 112):
            s.dot(2.5, y, 1.1, "#c8b27a")
    s.head(151, 23.5, "#4b3626")
    s.cap(151, 23.5, "#4a4641")


def child(s):
    """Example: a child of 120 cm in a pinafore. Replace."""
    for k in (-1, 1):
        s.shoe(k * 6, k, l=.7, top=14)
        s.limb([(k * 6, 50), (k * 6, 12)], [8, 6.5], "#2b2a2e")
        s.limb([(k * 11, 90), (k * 17, 76), (k * 17, 62)], [10, 9, 7], "#8a4b45")
        s.hand(k * 17, 58, 2.6)
    s.mir([(0, 97), (6, 96, 1), (14, 92), (13, 78), (21, 42, 1)], "#8a4b45")
    s.mir([(0, 92), (9, 92, 1), (10, 78), (17, 46, 1)], "#eee8da", tex="linen", folds=[[(-6, 76), (-9, 48)], [(6, 76), (9, 48)]])
    s.head(99, 19, "#8a5f35", child=True)


PEOPLE = [("Man", man, 178, 45), ("Child", child, 120, 120)]  # name, function, height, place on the ground line
WIDTH = 165  # cm of the whole line-up
TEX='''<linearGradient id="sh"><stop offset="0" stop-color="#fff" stop-opacity=".10"/><stop offset=".45" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".30"/></linearGradient>
<pattern id="twill" width="5" height="5" patternUnits="userSpaceOnUse"><path d="M0 5L5 0" stroke="#fff" stroke-opacity=".09" stroke-width="1.1"/></pattern>
<pattern id="cord" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M2 0V6" stroke="#000" stroke-opacity=".28" stroke-width="2"/></pattern>
<pattern id="linen" width="5" height="5" patternUnits="userSpaceOnUse"><path d="M0 1H5M1 0V5" stroke="#000" stroke-opacity=".08" stroke-width="1"/></pattern>
<pattern id="stripe" width="15" height="9" patternUnits="userSpaceOnUse"><path d="M4 0V9" stroke="#22324a" stroke-width="3"/><path d="M10 0V9" stroke="#eee8d8" stroke-width="2"/></pattern>
<pattern id="check" width="14" height="14" patternUnits="userSpaceOnUse"><path d="M0 3H14M3 0V14" stroke="#f0ddd0" stroke-opacity=".55" stroke-width="2"/><path d="M0 10H14M10 0V14" stroke="#3e2226" stroke-opacity=".4" stroke-width="2"/></pattern>
<pattern id="spot" width="13" height="13" patternUnits="userSpaceOnUse"><circle cx="3" cy="3" r="1.5" fill="#fff" fill-opacity=".8"/><circle cx="9.5" cy="9.5" r="1.5" fill="#fff" fill-opacity=".8"/></pattern>
<pattern id="dots" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="3" cy="3" r="1.5" fill="#222" fill-opacity=".5"/></pattern>
<pattern id="lace" width="7" height="7" patternUnits="userSpaceOnUse"><circle cx="3.5" cy="3.5" r="2" fill="none" stroke="#8d8370" stroke-opacity=".8" stroke-width=".8"/></pattern>
<pattern id="wood" width="16" height="6" patternUnits="userSpaceOnUse"><path d="M0 2C5 0 9 4 16 2" stroke="#6b4518" stroke-opacity=".35" fill="none"/></pattern>
<pattern id="basket" width="14" height="10" patternUnits="userSpaceOnUse"><path d="M0 2H7M7 7H14" stroke="#5f431d" stroke-width="2.6"/><path d="M7 0V10M14 0V10" stroke="#5f431d" stroke-opacity=".5" stroke-width="1"/></pattern>'''


def line_up(sil=False, back=False, S=3.4):
    top = max(p[2] for p in PEOPLE) + 24
    body, defs = f'<rect width="100%" height="100%" fill="#f1ece0"/>', ""
    for name, draw, height, x in PEOPLE:
        g = Fig(WIDTH - x if back else x, top, S, sil, back)
        if not sil:
            body += f'<ellipse cx="{g.cx * S}" cy="{top * S}" rx="{height * .19 * S}" ry="{3 * S}" opacity=".18"/>'
        draw(g)
        body += "".join(g.o) + f'<text x="{g.cx * S}" y="{(top + 13) * S}" font-family="sans-serif" font-size="25" font-weight="700" text-anchor="middle" fill="{INK}">{name}</text>'
        defs += "".join(g.defs)
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH * S:.0f}" height="{(top + 20) * S:.0f}"><defs>{TEX}{defs}</defs>{body}</svg>'


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "img")
    out.mkdir(parents=True, exist_ok=True)
    jobs = {"figure": line_up(), "back": line_up(back=True), "silhouette": line_up(sil=True)}
    for name, svg in jobs.items():
        (out / f"{name}.svg").write_text(svg, encoding="utf-8")
    chrome = next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser"))), None)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("SVG written; no Playwright, so no JPG")
    with sync_playwright() as p:
        browser = p.chromium.launch(**({"executable_path": chrome, "args": ["--no-sandbox"]} if chrome else {}))
        page = browser.new_page()
        for name, svg in jobs.items():
            page.set_content(f'<body style="margin:0">{svg}</body>')
            page.locator("svg").first.screenshot(path=str(out / f"{name}.jpg"), type="jpeg", quality=88)
