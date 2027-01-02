"""Trace the visible moving pieces out of the layers that extract.py packs.

Called by extract.py. Each section reads one donor and is skipped when that donor is missing. The masks were
traced on Factorio 2.1.28 and need a fresh look when a donor sheet changes.
"""
import json
import numpy as np
from PIL import Image,ImageDraw
from scipy import ndimage as nd
from scipy.interpolate import CubicSpline
from kit import Missing

def isolate(out,items,export,section):
    """section runs a function at once and records it when it raises Missing."""
    originals=items.copy()
    layers={r['reference']:r for r in originals if r['kind']=='Layer'}
    sources={r['name']:r for r in originals}
    def load(key):
        nonlocal src,a,y,x,n,t,delta,signal
        src=layers.get(key) if type(key)==int else sources.get(key)
        if not src:raise Missing(f'part {key}')
        im=Image.open(out/src['sheet']).convert('RGBA')
        w,h,c,n=[src[k] for k in ('width','height','columns','frames')]
        a=np.stack([np.array(im.crop((i%c*w,i//c*h,i%c*w+w,i//c*h+h))) for i in range(n)])
        y,x=np.mgrid[:h,:w]+.5
        t=np.arange(n)*2*np.pi/n
        rgb=a[:,:,:,:3].astype('float32')*(a[:,:,:,3:]/np.float32(255))
        delta=rgb.std(axis=0).mean(axis=2)
        signal=rgb.mean(axis=3)
    src=a=y=x=n=t=delta=signal=None
    def ellipse(cx,cy,rx,ry):
        return np.clip(.5+(1-np.hypot((x-cx)/rx,(y-cy)/ry))*min(rx,ry),0,1)
    def line(ax,ay,bx,by,r):
        u=np.clip(((x-ax)*(bx-ax)+(y-ay)*(by-ay))/max(.01,(bx-ax)**2+(by-ay)**2),0,1)
        return np.clip(r+.5-np.hypot(x-ax-u*(bx-ax),y-ay-u*(by-ay)),0,1)
    def poly(*points):
        m=Image.new('L',(x.shape[1]*3,x.shape[0]*3))
        ImageDraw.Draw(m).polygon([(round(u*3),round(v*3)) for u,v in points],255)
        return np.array(m.resize(x.shape[::-1],Image.Resampling.BOX))/255
    def smooth(m,s=.56):
        return nd.gaussian_filter(m.astype(float),s)
    def path(points):
        return CubicSpline(np.linspace(0,n,len(points)+1),[*points,points[0]],bc_type='periodic')(np.arange(n))
    def part(name,anchor,mask,tip,label='Pivot',family=None):
        # One shared canvas, even for fully hidden steps. Never resize or repaint donor pixels.
        frames=[]
        # Use the least opaque sample where the rear mechanism brushes the fixed lip.
        rim_alpha=a[:,:,:,3].min(axis=0) if name.endswith('-in-rim') else None
        for i,b in enumerate(a):
            m=mask(i) if callable(mask) else mask
            z=b.copy()
            z[:,:,3]=np.rint((b[:,:,3] if rim_alpha is None else rim_alpha)*np.clip(m,0,1)).astype('uint8')
            z[z[:,:,3]==0]=0
            frames.append(Image.fromarray(z))
        r=None
        if 'source_crop' in src:
            r={'id':src['reference'],'meta':src['source_fields'],'name':src['donor'],'pack':src['pack'],'motion':src['motion'],
               'w':src['width'],'h':src['height']}
            r['meta']={**r['meta'],'shift':[(size/2-v)*src['scale']/32 for size,v in zip(a.shape[1:3][::-1],src['anchors']['Source origin'])]}
        export(name,family or src['family'],src['source'] if r else 'parent/'+src['name'],frames,tip,anchor,label,r,src['speed'],kind='Part')
        row=items[-1]
        row.update(parent=src['name'],collection='Traced',pack=src['pack'],source=src['source'])
        if not r:
            ox,oy=row['anchors'][label]
            row['parent_crop']=[anchor[0]-ox,anchor[1]-oy,anchor[0]-ox+row['width'],anchor[1]-oy+row['height']]
        if r:
            row.update(source_fields=src['source_fields'],source_crop=[v+src['source_crop'][j%2] for j,v in enumerate(row['source_crop'])])
        if row['unique']<2:raise ValueError(name)
    @section
    def pumpjack():
        load(278)
        # The beam is exposed on both sides of its bearing. Fit a line to its top edge in every cell.
        def beam(i):
            cols=np.r_[72:95,145:178]
            m,b=np.polyfit(cols+.5,(a[i,:,cols,3]>145).argmax(axis=1),1)
            upper=m*x+b
            head=(x<54+max(0,m)*32)&(y<upper+72)&(y<np.maximum(74,upper+59))&(x>17)
            return smooth(head|((x>16)&(y>=upper-.7)&(y<upper+20.5+m*m*9))|((x<17)&(y<upper+44)&(x>15)))
        part('pumpjack-walking-beam',(119,48),beam,'Seat the beam over a fixed fulcrum. The horsehead is on the left.')
        def wire(i):
            col=a[i,:,13,3]
            end=np.where(col[:110]>50)[0]
            return smooth((x>11)&(x<16)&(y<min(110,end[-1]+1 if len(end) else 100)))
        part('pumpjack-polished-rod',(14,90),wire,'Fit the thin rod through a fixed packing gland.','Gland')
        # Follow the red counterweights on the exposed side of the flywheel.
        # The two lobes turn in parallel behind the support. Hide the near guard.
        for label,cy in [('back',102),('front',134)]:
            def weight(i):
                u=(x-173)/31
                v=(y-cy)/19
                m=(u*u+v*v<1)&(u*np.cos(t[i])-v*np.sin(t[i])>.09)
                if label=='back':
                    m&=~((x<183)&(y>99))
                else:
                    m&=~((x<147)&(y>130))
                m &= a[i,:,:,3]>80
                groups,_=nd.label(m)
                keep=np.where(np.bincount(groups.ravel())[1:]>15)[0]+1
                return smooth(np.isin(groups,keep))
            part('pumpjack-weight-'+label,(173,cy),weight,'Exposed half of the rotating mass. Place behind the drive guard.','Axle')
        # Two pins and an elbow measured every other frame. The green support
        # behind the rod is the same colour, so keep the path tied to the joints.
        track=path([(194,64,194,88,194,136),(194,62,194,86,194,135),
                    (194,59,194,84,192,134),(194,56,194,81,190,132),
                    (194,54,194,78,186,129),(193,52,193,77,181,126),
                    (193,52,192,77,175,125),(193,54,192,79,168,125),
                    (192,58,191,82,161,127),(191,64,190,86,156,131),
                    (190,70,189,92,154,137),(189,75,188,96,156,142),
                    (187,79,187,99,160,147),(186,81,186,102,165,150),
                    (186,82,186,102,171,151),(187,81,187,102,176,151),
                    (188,78,188,100,182,149),(190,75,190,98,187,146),
                    (192,71,192,95,191,143),(193,67,193,92,193,139)])
        def connecting(i):
            ax,ay,bx,by,px,py=track[i]
            return np.maximum.reduce([line(ax,ay,bx,by,2.55),ellipse(bx,by,3.3,4),
                                      line(bx,by,px,py,2.45),ellipse(px,py,3.5,3.2)])
        part('pumpjack-pitman',(192,55),connecting,'Visible near link from the beam end to the crank.','Upper guide')
    # The two turbine views have slightly different projected ellipses.
    for key,face,cx,cy,rx,ry in [(331,'across',192,52,55.5,39),(329,'upright',100,83,61,43)]:
        @section
        def turbine():
            load(key)
            part('turbine-rotor-'+face,(cx,cy+2),ellipse(cx,cy,rx,ry),'Seat inside a ring. The fan guard crosses the blades.','Shaft')
    @section
    def refinery():
        load(57)
        part('refinery-impeller',(14,100),ellipse(14,100,13.4,9.6),'Recess in a small vent.','Shaft','Fans and rotors')
        part('refinery-top-pulley',(45,10),ellipse(45,10,12,8),'Exposed upper pulley with the belt crossing its face.','Hub')
        part('refinery-ring-gear',(48,33),poly((28,24),(31,20),(34,29),(39,36),(48,39),(59,39),(63,45),(57,53),(46,57),(36,52),(28,41)),'Place the exposed arc below a drive cap.','Hub')
        part('refinery-toothed-belt',(47,81),poly((44,59),(53,57),(54,65),(51,82),(52,105),(49,110),(41,109),(39,100),(40,80)),'Run the exposed belt between two pulleys.','Belt centre')
    @section
    def steam_engine():
        load(319)
        # The three valves run at different phases. Track the crosshead from the bright top cap.
        for j,cx in enumerate([69,169,269]):
            # Follow each crosshead through the dark return stroke. A highlight on the
            # stationary bracket can be brighter than the moving cap for several steps.
            heights=path([[19,26,29,26,19,10,5,10],
                          [26,16,6,5,10,18,26,29],
                          [26,29,23,14,8,5,12,19]][j])
            def lift(i):
                h=heights[i]+.5
                return np.maximum.reduce([line(cx-7,h,cx+1,h,2.1),line(cx,h-2,cx,42,1.45),ellipse(cx,43,4,4.8),line(cx-7,20,cx-7,h,1.7)])
            part('steam-valve-lift-'+str(j+1),(cx,44),lift,'The shaft disappears into the cylinder at the guide.','Guide')
        # Countershaft, eccentric and rocker share the same clock. Paths use eight measured positions.
        def rocker(i):
            ang=-.04-.235*np.sin(t[i])
            return np.maximum.reduce([line(221-39*np.cos(ang),134-39*np.sin(ang),221+38*np.cos(ang),134+38*np.sin(ang),5.4),
                                      ellipse(221,135,11,11),ellipse(221,139,9,7)])
        part('steam-beam',(221,138),rocker,'Seat over the two crank links.')
        def eccentric(i):
            bx=225-19*np.sin(t[i]+.1);by=213+15*np.cos(t[i]+.1)
            return np.maximum.reduce([ellipse(225,213,12,10),line(225,213,bx,by,8),ellipse(bx,by,8.3,7)])
        part('steam-counterweight',(225,213),eccentric,'Place below the drive gears.','Axle')
        def crank(i):
            return line(221,139,221+6-14*np.cos(t[i]+.27),139+17-5*np.sin(t[i]-.3),4.5)
        part('steam-crank-link',(221,139),crank,'Join the upper pin to the rocker.')
        for j,(cx,cy,rx,ry) in enumerate([(195,180,23.8,18.6),(231,173,15,12),(259,154,16,10)]):
            # The entire rim stays visible through the dark part of the turn.
            part('steam-gear-'+str(j+1),(cx,cy),ellipse(cx,cy,rx*1.03,ry*1.03),'Keep the hub fixed. The connecting link crosses the visible face.','Hub')
        # The moving cylinder is visible only through four gaps between the rails.
        # Keep that occlusion. Lifting out the rails leaves four strips on one shared clock.
        slots=[(158,3.1),(172,3.9),(187,3.4),(202,3.3)]
        body=np.clip((signal.max(axis=0)-6)/14,0,1)
        barrel=np.clip((delta-2)/6,0,1)
        def slide(cy,ry):
            mask=ellipse(74,cy,15,ry+.9)
            return mask*body*barrel
        for j,(cy,ry) in enumerate(slots):
            part('steam-piston-slide-'+str(j+1),(75,cy),slide(cy,ry),'Exposed cylinder through one guide slot. Align all four by Source origin.','Guide')
        part('steam-piston-cylinder',(75,180),np.maximum.reduce([slide(cy,ry) for cy,ry in slots]),'Four visible sections of the same cylinder. Place the guides in front.','Guide')
        def piston(i):
            # Link behind the rocker arm.
            px=185+6*np.sin(t[i]);py=114+5*np.cos(t[i])
            return np.maximum(line(162,133,px,py,3.5),line(132,125,162,133,3.4))
        part('steam-piston-link',(162,133),piston,'Use behind the main beam and above the piston guide.','Joint')
        part('steam-flywheel-edge',(125,179),poly((120,159),(124,154),(129,155),(130,195),(127,201),(121,200)),'Exposed ribbed rim viewed edge on.','Shaft')
    @section
    def steam_engine_upright():
        load(317)
        # Profile view. The handle follows an elliptical path around the joint.
        for j,(cy,phase) in enumerate([(12,0),(83,10.67),(155,21.33)]):
            def profile(i):
                angle=(i+phase)*2*np.pi/n
                u=128-13*np.cos(angle)-4*np.sin(angle)
                v=cy-3+10*np.sin(angle)
                return np.maximum.reduce([line(128,cy,u,v,2.1),ellipse(u,v,2.6,3),line(u,v,116,cy+28,1.7),ellipse(116,cy+28,3.8,3)])
            part('steam-side-valve-'+str(j+1),(128,cy),profile,'Visible linkage in the upright engine view.')
        part('steam-edge-drive',(26,208),ellipse(26,208,5,35),'Fit the narrow edge of the moving wheel behind a rail.','Axle')
        part('steam-belt-return',(48,143),poly((30,147),(32,138),(42,137),(55,138),(60,144),(60,149),(49,144),(41,144)),'Visible upper return on the upright engine.','Axis')
    # Assembler levers share a cycle but have different attachment points.
    for tier,key in enumerate([2,21,40],1):
        @section
        def assembler():
            load(key)
            cx,mid,amp,end,base,fanx,fany,rad=[(15,22,7,59,45,18,76,7),(24,22,10,75,43,20,71,8),(13,31,11,51,56,13,70,12)][tier-1]
            def lever(i):
                top=mid+amp*np.cos(t[i]-.3)+(3 if tier==3 else 0)
                p=(end-(1-np.cos(t[i]-.3))*[8,11,7][tier-1],base)
                return np.maximum.reduce([line(cx,top,*p,4.2),ellipse(cx,top,8,7),ellipse(*p,4,5)])
            part('assembler-'+str(tier)+'-lever',(cx,mid),lever,'The bearing slides in a guide. Allow clearance above and below.','Guide')
            part('assembler-'+str(tier)+'-fan',(fanx,fany),ellipse(fanx,fany,rad,rad*.72),'Place behind a vent lip.','Hub','Fans and rotors')
            if tier==1:
                part('assembler-1-spindle',(63,77),ellipse(63,77,16,11),'Visible face of the centre gear.','Hub')
            if tier==2:
                part('assembler-2-chain',(96,50),np.maximum(line(64,61,116,44,2.35),line(116,44,129,46,2.1)),'The chain runs on a fixed diagonal guide.','Guide')
            if tier==3:
                part('assembler-3-chain',(85,46),np.maximum(line(52,55,112,37,2.7),line(112,37,128,39,2.4)),'Fit a sprocket at each end.','Guide')
            if tier>1:
                def ram(i):
                    xx,yy=(87,82) if tier==2 else (91,56)
                    yy+=11*(1-np.cos(2*t[i]))/2
                    return np.maximum(ellipse(xx,yy,11,7.4),line(xx,yy,xx,yy+12,9.7))
                part('assembler-'+str(tier)+'-press',(87,108) if tier==2 else (91,82),ram,'Place the ram inside a fixed sleeve.','Sleeve')
            # The front gears are inclined. Their visible rims are arcs above an occluding deck.
            rims={1:[(23,137,24,18),(55,145,15,13),(97,147,14,12)],
                  2:[(31,145,24,21),(58,142,21,22),(90,145,13,12)],
                  3:[(17,144,20,21),(47,138,19,20),(93,148,17,13)]}
            for j,(xx,yy,rx,ry) in enumerate(rims[tier]):
                def arc(i):
                    u=x-xx
                    v=y-yy+.55*u
                    outer=np.hypot(u/rx,v/ry)
                    m=(outer<1.15)&(outer>.52)&(v<1)&(delta>6)
                    groups,_=nd.label(nd.binary_closing(m,iterations=1))
                    return smooth(groups==(np.argmax(np.bincount(groups.ravel())[1:])+1))
                part('assembler-'+str(tier)+'-rim-'+str(j+1),(xx,yy),arc,'Visible gear arc only. Fit behind a foreground panel.','Hub')
    @section
    def centrifuge():
        load(151)
        # Track the three separate plungers and their paired yellow rails.
        for name,cx,cy,tx,ty,phase in [('rear',100,64,52,9,0),('left',54,130,24,65,3),('right',151,129,175,68,-10)]:
            # Locate the circular dark bearing at the end of the yellow fork from its bright side rails.
            r,g,b=[a[:,:,:,j].astype(float) for j in range(3)]
            yellow=(r>b*1.65+16)&(g>b*1.35+8)&(r>55)&(g>35)
            ys=[]
            for i in range(n):
                cand=yellow[i]& (np.abs(x-cx)<9)&(y>cy-35)&(y<cy+15)
                ys.append(np.percentile(y[cand],96) if cand.any() else cy-10)
            ys=nd.gaussian_filter1d(nd.median_filter(ys,3,mode='wrap'),1,mode='wrap')
            def fork(i):
                ey=ys[i]-8
                if name=='rear':
                    v=7+(ey-47)*.17
                    tx0=52+(ey-47)*.2
                    return np.maximum.reduce([line(tx0-5,v+4,97,ey+1,2.4),line(tx0+5,v-4,104,ey-7,2.4),
                        line(tx0-5,v+4,tx0+5,v-4,1.8),line(97,ey+1,104,ey-7,2.3),ellipse(101,ey,6.8,6)])
                offset=5.6
                v=ty+(ey-cy+18)*.42
                return np.maximum.reduce([line(tx-offset,v+3,cx-offset,ey+3,1.85),line(tx+offset,v-3,cx+offset,ey-3,1.85),
                           line(tx-offset,v+3,tx+offset,v-3,2.1),ellipse(cx,ey,7,6)])
            part('centrifuge-'+name+'-fork',(cx,cy),fork,'Moving twin rails and end bearing. Mount over the matching plunger.','Bore')
            def plunger(i):
                h=min(ys[i]+2,cy+4)
                return np.maximum(ellipse(cx,h,19,13),line(cx,h,cx,max(h,cy-2),17)*ellipse(cx,cy,21,16))
            part('centrifuge-'+name+'-plunger',(cx,cy),plunger,'Recess the lower edge into a vessel mouth.','Bore')
    @section
    def crusher_upright():
        load(2078)
        # Each drum shows six offset disks. Their dark shoulders alternate at the nip.
        # Hold the shadow between the discs for the entire cycle. Split it once
        # along the nip, so the two shafts also line up when placed separately.
        mid=101+3.3*np.cos((x-28)*np.pi/15.6)
        # Follow the projected ends of all six discs. Keep the dark throat intact
        # and roll off the outside edge without drawing the adjacent steel frame.
        centres=np.array([28.4,44,59.5,75,90.5,106])
        dx=np.min(np.abs(x[...,None]-centres),axis=2)
        tips=np.clip((dx-3.4)/3.7,0,1)
        relief=tips*tips*(3-2*tips)
        outer=np.maximum(0,np.abs(x-67.25)-40.5)
        top=64.4+7.7*relief+.16*outer**2
        bottom=143.2-4.9*relief-.24*outer**2
        shadow=np.clip(np.minimum.reduce([y-top,bottom-y,x-23.1,111.4-x])+.5,0,1)
        shadow=smooth(shadow,.52)
        for j,cy in enumerate((84,124)):
            bank=shadow*(y<mid if j==0 else y>=mid)
            part('crusher-vertical-'+['upper','lower'][j],(68,cy),bank,'Align the two exposed cutter shafts using Source origin.','Axle')
            for k,xx in enumerate([28,44,59,75,90,106]):
                disk=bank*smooth((np.abs(x-xx)<5.1)&(np.abs(y-cy)<20-5*(np.abs(x-xx)/5)**3))
                part('crusher-'+['upper','lower'][j]+'-disc-'+str(k+1),(xx,cy),disk,'One visible cutter. The adjoining shaft covers the hidden side.','Axle')
        part('crusher-vertical-pair',(68,103),shadow,'Use the vertical feed opening as a guide.','Throat')
        # Keep the original cast lip as an option for an exposed hopper opening.
        vertical=poly((17,61),(23,46),(29,43),(106,43),(113,47),(116,65),
                      (116,134),(114,148),(106,154),(30,154),(18,145),(15,134))
        part('crusher-vertical-in-rim',(68,103),smooth(vertical),'Seat the cast rim on the hopper deck. Includes both shafts and the recessed shadows.','Throat')
    @section
    def crusher_level():
        load(2080)
        horizontal=poly((23,42),(29,35),(38,31),(66,31),(73,26),(99,26),
                        (101,31),(127,30),(136,35),(139,43),(139,116),(129,131),
                        (107,133),(91,130),(84,130),(37,136),(24,130),(20,121))
        part('crusher-in-rim',(80,80),smooth(horizontal),'Both shafts and the narrow steel lip. The drive overlaps the front edge.','Throat')
    # Each wheel sheet includes two static beams. Trace the rotating teeth at their ends.
    for key,face in zip(range(2287,2291),'NESW'):
        @section
        def drill_wheels():
            load(key)
            if face in 'NS':
                pins=[(9,28),(41,13),(9,111),(41,126),(257,13),(288,28),(257,126),(288,111)]
            else:
                pins=[(23,34),(42,7),(163,7),(184,34),(22,249),(42,267),(164,267),(185,249)]
            rim_light=nd.gaussian_filter(signal.max(axis=0),.55)
            for j,(cx,cy) in enumerate(pins):
                def wheel():
                    hub=ellipse(cx,cy,12.6,11.4)
                    teeth=ellipse(cx,cy,17,16)
                    m=(hub>.5)|((teeth>.5)&(delta>3)&(rim_light>14))
                    groups,_=nd.label(nd.binary_opening(nd.binary_closing(m,iterations=1),iterations=1))
                    return smooth(groups==groups[cy,cx])
                part('drill-'+face+'-wheel-'+str(j+1),(cx,cy),wheel(),'Only the exposed face and teeth. Attach behind the travelling beam.','Axle')
    @section
    def drill_head():
        load(2281)
        tops=[np.where(im[:,:,3]>200)[0].min() for im in a]
        for sign in [-1,1]:
            def head(i):
                y0=tops[i]
                u=(x-84)*sign
                m=(u>1)&(u>np.interp(y-y0,[0,74,88,100,123,155,182],[39,39,22,8,5,15,26]))
                m&=(a[i,:,:,3]>0)&(y>y0+37)
                m=nd.binary_opening(m,iterations=1)
                groups,_=nd.label(m)
                return smooth(groups==(1+np.argmax(np.bincount(groups.ravel())[1:])))
            part('drill-cutter-'+('left' if sign<0 else 'right'),(84,86),head,'The cutter moves vertically with its lift. Place behind a common drive shaft.','Drill axis')
    # Transparent source layers already separate the hatch and the coupling mechanisms.
    # Remove the diffuse ground shadow from the moving bay shutter.
    @section
    def cargo_bay():
        load(2944)
        part('bay-shutter',(81,47),lambda i:smooth(nd.binary_opening((a[i,:,:,3]>190)&(y<94),iterations=4)),'The slats retract into the roller. Keep both end stops.','Hatch')
    @section
    def fusion_coil():
        load('hot-coil')
        part('fusion-coil-belt',(112,94),poly((108,50),(120,50),(116,109),(113,144),(101,144),(105,105)),'Moving copper links without the generator casing.','Centreline')
        part('fusion-pinion',(81,81),ellipse(81,81,10,11)*(x<89),'The teeth disappear behind a cover on the right.','Hub')
    @section
    def level_glass():
        load('level-glass')
        def liquid(i):
            u=2*np.pi*x/76
            top=44*.42+1.9*np.sin(u+t[i])+.8*np.sin(2*u-2*t[i])
            bottom=44*.72+1.3*np.sin(u-t[i]+1)+.7*np.sin(3*u+t[i])
            return smooth((x>=8)&(x<68)&(y>=top-.6)&(y<=bottom+.5))
        part('level-glass-liquid',(38,22),liquid,'Animated amber liquid and bubbles. Place behind a bezel.','Window')
    @section
    def lab_dome():
        load(172)
        panes=nd.binary_opening(delta>5,iterations=1)
        part('lab-window-light',(97,88),smooth(panes),'Illumination visible through the dome panes. Pair with the original light layer.','Dome')
    # Separate the two rotation phases. Remove stationary ground fittings and the exposed base.
    for key,phase in [(2139,'start'),(2141,'continue')]:
        @section
        def electromagnetic_plant():
            load(key)
            cx=113 if key==2139 else 109
            cy=221 if key==2139 else 215
            floor=ellipse(cx,cy,100,56)
            moving=nd.gaussian_filter(delta,1.1)>6
            def carriage(i):
                # Retain dark faces even where adjacent frames look alike.
                m=(a[i,:,:,3]>0)&moving&((y<cy)|(floor>.6))
                m=nd.binary_closing(m,iterations=3)
                m=nd.binary_opening(m,iterations=2)
                group,count=nd.label(m)
                return smooth(np.isin(group,np.where(np.bincount(group.ravel())[1:]>150)[0]+1))
            part('electromagnetic-carriage-'+phase,(cx,cy),carriage,'Rotating carriage. The central spindle and lower rim overlap it in the donor.','Turntable')


            # Hand-checked positions of the small globe as it travels around the upper platform.
            points=[(133,67),(130,70),(127,72),(123,74),(120,75),(117,76),(114,76),(109,76),(104,75),(100,74),(96,71),(94,69),(93,67),(91,63),(92,60),(92,56),(92,53),(93,51),(97,49),(100,47),(104,46),(110,45),(117,44),(120,44),(123,45),(126,47),(129,49),(132,52),(133,54)] if key==2139 else [(126,44),(129,47),(129,50),(129,53),(127,56)]
            orbit=CubicSpline(np.arange(len(points))*4,points)(np.arange(n))
            part('electromagnetic-globe-'+phase,(cx,cy),lambda i:ellipse(*orbit[i],12.8,12.2),'The globe follows its original orbital path. Use the turntable anchor for both phases.','Turntable')

    # Preserve original rows and file paths. Use a separate filter to distinguish native
    # isolated layers from composite references and previously cut mechanisms.
    composite={2,21,40,57,151,172,278,317,319,329,331,573,575,2078,2080,2139,2141,2281,2287,2288,2289,2290,2944}
    done={'crusher-teeth','crusher-roller-left','crusher-roller-right','basin-water','level-glass-light'}
    for r in originals:
        if r['frames']==1:r['collection']='Still'
        elif r['kind']=='Layer' and r['reference'] not in composite:r['collection']='Native'
        elif r['name'] in done:r['collection']='Traced'
        else:r['collection']='Assembly'
    for r in items:
        sidecar=(out/r['sheet']).with_suffix('.json')
        sidecar.write_text(json.dumps(r,indent=2),encoding='utf8')
    # Map every original to the visible cuts that take its place in the moving parts view.
    aliases={573:317,575:319,2080:2080}
    related={'steam-valve':319,'piston-and-gearbox':319,'crank-and-gears':319,'piston-slide':319,
             'turbine-housing':331,'fan-in-rim':331,'fan-blades':331,'chain-drive':21,'rocker-drive':278}
    coverage=[]
    for r in originals:
        ref=related.get(r['name'],r.get('reference'))
        ref=aliases.get(ref,ref)
        replacements=[x['name'] for x in items if x['collection']=='Traced' and
                      (x.get('parent')==r['name'] or (ref and ref==x.get('reference')))]
        if r['name']=='sump': replacements=['No distinct moving part. Only shading changes.']
        if r['collection'] in ('Still','Native','Traced'):replacements=[r['name']]
        # A parent whose own cuts were skipped stands for itself.
        coverage.append(dict(original=r['name'],collection=r['collection'],parts=replacements or [r['name']]))
    (out/'coverage.json').write_text(json.dumps(coverage,indent=2),encoding='utf8')
