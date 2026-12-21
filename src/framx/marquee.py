"""A theatre marquee. Draw the set and the type once, then reveal them in frame time."""
from math import cos, pi
from random import Random

from PIL import Image, ImageDraw

from .kinetic import _ease, _ink, _mix, _rgb, _set


def layout(size, title, label):
    w, h = size
    u = min(size)
    wide = w >= h * 1.26
    # Reserve the ends of the stage for ornament. On a poster the main
    # lettering can break into several large, optically centred lines.
    for factor in (1, .9, .8, .7, .6):
        rows = []
        y = 0
        for role, copy, em, width, lines in [
            *([("label", label, .035, .65, 1)] if label else []),
            ("display", title[0], .285 if wide else .326, .815, 1 if wide and len(title[0]) < 14 and "\n" not in title[0] else 3),
            *(("headline", detail, .075, .72, 2) for detail in title[1:]),
        ]:
            for line, font in _set(copy, role, w*width, u*em*factor, lines):
                l, t, r, b = font.getbbox(line)
                if r-l > w*.84 or b-t < 1:
                    raise ValueError("The title doesn't fit. Use fewer words or a larger frame.")
                rows.append((role, line, font, (l,t,r,b), y))
                y += (b-t) + u*(.036 if role == "display" else .020)*factor
            y += u*(.053 if role == "display" else .022)*factor
        height = rows[-1][-1] + rows[-1][3][3] - rows[-1][3][1]
        if height < h * .59:
            top = round(h*.50 - height/2)
            return [(role, line, font, bounds, round(top+y)) for role,line,font,bounds,y in rows]
    raise ValueError("Too much copy for a marquee. Shorten it or add a second title.")


def _star(draw, x, y, r, colour):
    draw.polygon([(x, y-r), (x+.18*r, y-.22*r), (x+.74*r, y), (x+.18*r, y+.22*r),
                  (x, y+r), (x-.18*r, y+.22*r), (x-.74*r, y), (x-.18*r, y-.22*r)], fill=colour)


def _set_design(size, bg, accent, ink):
    import numpy as np

    w,h = size
    u = min(size)
    sky = _mix(bg, ink, .19)
    y, x = np.ogrid[-.8:.2:complex(0,h), -.5:.5:complex(0,w)]
    field = np.maximum(.0, 1 - (x*1.65)**2 - (y*1.35)**2)**2
    # Low-contrast beams fan out behind the skyline. Design the field in
    # portrait and landscape coordinates so the centre stays quiet behind type.
    beams = np.cos(34 * np.arctan2(x, .21 - y))
    field += .09 * np.maximum(0, beams)**2 * np.clip(1.2 + y, 0, 1)
    grain = np.random.default_rng(18).normal(0, 1.7, (h, w))
    pixels = np.empty((h, w, 3), dtype=np.uint8)
    for k in range(3):
        pixels[:, :, k] = np.clip(bg[k] + field*(sky[k]-bg[k]) + grain, 0, 255)
    canvas = Image.fromarray(pixels)
    d = ImageDraw.Draw(canvas)
    metal = _mix(bg, accent, .58)
    stroke = max(1,round(u*.0015))
    # Curved proscenium, in fine double rules.
    for inset, shade in ((.042, .38), (.049, .78), (.057, .27)):
        edge = round(inset*u)
        d.rounded_rectangle([edge,edge,w-edge,h-edge], round(.125*u), outline=_mix(bg,accent,shade), width=stroke)
    stars = Random(46)
    for _ in range(44):
        x, y = stars.uniform(.1, .9)*w, stars.uniform(.076, .22)*h
        if abs(x-w/2) > .29*u:
            r = stars.choice((.0013,.0018,.0021))*u
            colour = _mix(bg,accent,stars.uniform(.27,.75))
            d.ellipse((x-r,y-r,x+r,y+r),fill=colour)
    # Three planes of buildings. The rear plane takes its colour from the
    # skylight. Alternate warm and cool window lights with dark floors.
    rand = Random(79)
    for layer in range(3):
        x = 0
        while x < w:
            width = rand.uniform(.024,.068)*u
            peak = 1-abs(x/w - .5)*2
            roof = h - h*(rand.uniform(.13,.195) + .052*(1-peak)**3 - layer*.046)
            front = _mix(bg, ink, rand.uniform(.07,.13)) if layer == 0 else _mix(bg, (0,0,0), .11 if layer == 1 else .5)
            d.rectangle([x,roof,x+width,h],fill=front)
            if rand.random() > .5:
                d.rectangle([x+width*.2,roof-width*.32,x+width*.8,roof+1], fill=front)
            step = max(4,round((.009+.002*layer)*u))
            side = round(x + width * .77)
            d.rectangle((side,roof,x+width,h),fill=_mix(front,(0,0,0),.24))
            for yy in range(round(roof)+step, h, step):
                if rand.random() < .32:
                    continue
                for xx in range(round(x)+step//2, side, step):
                    if rand.random() > .56:
                        lamp = accent if rand.random() < .75 else ink
                        light = _mix(front,lamp,rand.uniform(.42,.94) * (.7 if layer == 0 else 1))
                        d.rectangle((xx,yy,xx+max(stroke,step//4),yy+max(2*stroke,step//3)), fill=light)
            x += width
    for side in (-1,1):
        def rail(x):
            return w/2+side*(w/2-u*x)

        # A stepped brass pilaster on each side anchors the bottom edge.
        for j in range(4):
            outer, inner = .012*j, .129-.019*j
            high = (.175+j*.034)*u
            pts = [(rail(outer),h), (rail(outer),h-high), (rail(inner),h-high), (rail(inner),h)]
            d.polygon(pts, fill=_mix(bg, (0,0,0), .52))
            d.line(pts, fill=metal, width=stroke)
            if j == 3:
                mid = .5 * (outer+inner)
                d.line([(rail(mid),h-high),(rail(mid),h-high-u*.06)], fill=accent, width=stroke)
                _star(d, rail(mid), h-high-u*.061, .01*u, accent)
        for k in range(9):
            x = rail(.043+k*.003)
            d.line([(x,h-.253*u),(x,h)], fill=_mix(bg,accent,.22+k%2*.18), width=stroke)
    return canvas


def _lettering(line, role, font, bounds, width):
    """Open up tightly set capitals. Leave complex scripts and ligatures to the font engine."""
    l, t, r, b = bounds
    gap = 0.
    if len(line) > 1 and line.isascii() and line.isupper():
        room = (width * .825 - (r-l)) / (len(line)-1)
        gap = max(0., min(room, font.size * (.019 if role == "display" else .095)))
    if gap < .5:
        gap = 0.
    mask = Image.new("L", (r-l+round(gap*(len(line)-1)), b-t))
    draw = ImageDraw.Draw(mask)
    if not gap:
        draw.text((-l,-t), line, fill=255, font=font)
    else:
        for i, ch in enumerate(line):
            x = font.getlength(line[:i+1]) - font.getlength(ch) + gap*i
            draw.text((round(x)-l,-t), ch, fill=255, font=font)
    return mask


class Marquee:
    def __init__(self, size, title, motion, background):
        self.size = size
        self.bg, self.accent = _rgb(background), _rgb(motion["accent"])
        self.ink = _ink(self.bg)
        self.canvas = _set_design(size, self.bg, self.accent, self.ink)
        self.lines = []
        for role, line, font, bounds, y in layout(size, title, motion.get("label", "")):
            mask = _lettering(line, role, font, bounds, size[0])
            self.lines.append((role, mask, y))
        self.hold = None

    def frame(self, seconds, duration):
        w, h = self.size
        u = min(w,h)
        clock = min(1., seconds / min(1.28, duration * .57))
        if clock == 1 and self.hold is not None:
            return self.hold
        image = self.canvas.copy()
        draw = ImageDraw.Draw(image)
        gold = _mix(self.accent, self.ink, .16)
        top = self.lines[0][2]
        reveal = _ease(clock * 1.65)
        radius = min(.067*u, (top-.06*u)*.31)
        y = (top+.057*u)/2
        stroke = max(1, round(.002*u))
        for sign in (-1, 1):
            x = w*.5 + sign*radius*1.2
            reach = .154*u*reveal
            draw.line([x,y,x+sign*reach,y], fill=self.accent, width=stroke)
            draw.line([x+sign*.027*u,y+.008*u,x+sign*reach,y+.008*u], fill=gold, width=stroke)
        _star(draw, w/2, y, radius*(.52+.48*reveal), gold)
        for x in (-.27, .27):
            _star(draw, w/2+u*x, y, radius*.25*reveal, self.accent)
        for i,(role,mask,baseline) in enumerate(self.lines):
            beat = max(0., min(1., clock*1.65 - (.08+.55*i/max(1,len(self.lines)-1))))
            if not beat:
                continue
            p = 1-(.5+.5*cos(pi*beat))**2
            x = (w-mask.width)//2
            lift = round((1-p)*mask.height)
            box = (x, baseline+lift, x+mask.width, baseline+mask.height)
            if box[3] <= box[1]:
                continue
            shown = mask if lift == 0 else mask.crop((0,0,mask.width,mask.height-lift))
            if role == "display":
                drop = max(1,round(u*.006))
                image.paste(_mix(self.bg,self.accent,.55),tuple(v+drop for v in box),shown)
                image.paste(self.ink,box,shown)
            else:
                colour = gold if role == "headline" else self.ink
                image.paste(colour,box,shown)
                if role == "headline":
                    mid = baseline + mask.height//2
                    length = min(u*.082, x*.49)*p
                    for s in (-1,1):
                        start = w/2+s*(mask.width/2+u*.023)
                        draw.line([start,mid,start+s*length,mid], fill=self.accent, width=stroke)
        if clock == 1:
            self.hold = image
        return image
