"""Motion poster with expanding wave fronts, refracted highlights and live type."""
from math import sin
import re

import numpy as np
from PIL import Image, ImageDraw

from .kinetic import _ease, _ink, _mix, _rgb, _set


def layout(size, title, label):
    """Set short ideographic titles in one vertical column on a narrow poster."""
    w, h = size
    u = min(size)
    vertical = h >= 1.5*w and re.fullmatch(r"[\u3400-\u9fff]{2,4}", title[0])
    headings = list(title[0]) if vertical else [title[0]]
    for scale in (1, .9, .8, .7, .6):
        rows = []
        y = 0
        items = [
            *([("label", label, .033, 1)] if label else []),
            *(("serif", text, .235 if vertical else .19, 1 if vertical else 3) for text in headings),
            *(("book", line, .058 if h >= w*1.5 else .048, 2) for line in title[1:]),
        ]
        for role, copy, em, lines in items:
            for line, font in _set(copy, role, w*.72, u*em*scale, lines):
                # Track only ideographs. Shaping, kerning and accents in all
                # other runs stay in the hands of the font renderer.
                pieces = list(line) if re.fullmatch(r"[\u3400-\u9fff]{2,7}", line) else [line]
                gap = round(font.size*(.17 if role == "serif" else .12))
                bounds = [font.getbbox(t) for t in pieces]
                width = sum(r-l for l, _, r, _ in bounds) + gap*(len(pieces)-1)
                top, bottom = min(b[1] for b in bounds), max(b[3] for b in bounds)
                if rows:
                    y += round(u*scale*(.069 if rows[-1][0] != role else .046 if role == "serif" else .031))
                rows.append((role, pieces, font, bounds, gap, top, width, bottom-top, y))
                y += bottom-top
        if y <= .61*h and all(0 < r[6] <= w*.84 and r[7] > 0 for r in rows):
            return rows, round((h-y)/2)
    raise ValueError("Too much text for a ripple poster. Shorten a line or make a second card.")


def _luminance(color):
    rgb = [(v/255)/12.92 if v < 11 else ((v/255+.055)/1.055)**2.4 for v in color]
    return sum(v*k for v, k in zip(rgb, (.2126, .7152, .0722)))


class _Surface:
    """Advect a radial wave profile through a tilted, slightly uneven surface.

    The expensive geometry and the lighting direction are constant across frames.
    Time only moves the wave crests, which are sampled from a one-dimensional profile.
    """
    def __init__(self, size, bg, accent, area):
        import cv2
        w, h = size
        k = min(1, 516/min(size), 1024/max(size))
        width, height = max(1, round(w*k)), max(1, round(h*k))
        yy, xx = np.indices((height, width), dtype=np.float32)
        x = (xx - width * .50)/min(width, height)
        y = (yy - height * .50)/min(width, height)
        # A low angle gives each front a brighter near edge.
        tilted = y*1.21 - .14*x
        r = np.hypot(x, tilted)
        a = np.arctan2(tilted, x)
        d = (r + np.minimum(r, .4) * (.047*np.sin(3*a + 4*r) + .021*np.cos(7*a - 6*r)
             + .009*np.sin(13*a+7*r) + .006*np.sin(24*a+1.4*r)) + .002*np.sin(57*x+33*y))
        self.radius = np.rint(d*2400).astype(np.intp)
        self.axis = np.arange(self.radius.max()+1, dtype=np.float32)/2400
        # Mask the ripples below the type. Leave open water around the letters.
        mask = np.clip((r - .16) * 6, 0, 1)
        mask = mask*mask*(3-2*mask) * np.clip(1.13 - .58*r, .15, 1)
        light = np.clip(.58+.47*np.cos(2*a + 1.5 - .55*np.sin(6*a+2*r)), .12, 1)
        # Reduce the highlights smoothly a few pixels before the type.
        distance = np.hypot(x/(area[0]+.05), y/(area[1]+.05))
        clear = np.clip((distance-.78)*1.6, 0, 1)
        mask *= .10 + .90*clear*clear*(3-2*clear)
        self.gain = mask*(.40 + 1.05*light**2)
        # Light shafts refract from a point above the frame. Cache the angular
        # field so animation only needs two one-dimensional lookups per frame.
        depth = (yy+.5)/height
        angle = np.arctan2(x+.29, (depth+.42)*height/min(width, height))
        self.bearing = np.rint((angle+1.58)*1500).astype(np.intp)
        self.angles = np.arange(self.bearing.max()+1, dtype=np.float32)/1500 - 1.58
        self.scatter = (clear**2*np.exp(-3.6*depth)*np.exp(-1.35*(angle-.32)**2)).astype(np.float32)
        self.warp = (np.sin(9*a-11*r)*.61 + np.cos(5*a+8*r)*.39).astype(np.float32)
        self.shimmer = mask*np.sin(4*a+2*np.sin(6*a+2*r)+14*r)
        soft = np.exp(-3.8*((x+.46)**2+(y+.38)**2)) + .72*np.exp(-4*((x-.59)**2+(y-.32)**2))
        rng = np.random.default_rng(181)
        self.diffuse = (4+11*clear)*soft + mask*(12*soft+1.7) + rng.normal(0,1.1,r.shape).astype(np.float32)
        # Out-of-focus particles reflect a little more light near the surface.
        m = rng.random(r.shape, dtype=np.float32)
        drops = np.maximum((m-.9989)*900, 0)
        self.diffuse += mask*cv2.GaussianBlur(drops, (7,7), .75)*(120+300*soft)
        rim = _mix(accent, _ink(bg), .21)
        self.colors = np.array([_mix(bg, rim, (i/255)**1.09) for i in range(256)], np.uint8).reshape(1,256,3)

    def sample(self, seconds, size):
        import cv2

        # A narrow caustic travels along the edge of a broader swell. The shadow on
        # the trailing side and its smaller secondary crest travel at the same speed.
        u = self.axis
        x = (u - .092*seconds - .059 + .116) % .232 - .116
        slope = (41*np.exp(-((x-.012)/.029)**2) - 38*np.exp(-((x+.023)/.019)**2)
                 + 129*np.exp(-(x/.0041)**2) + 39*np.exp(-((x-.011)/.0024)**2)
                 + 16*np.cos(x*426)*np.exp(-((x-.027)/.026)**2))
        phase = (u - .068*seconds + .087) % .19 - .095
        slope += 17*np.exp(-(phase/.011)**2)
        slope *= .94 + .18*np.cos(12*u - seconds)
        brightness = self.gain + .18*sin(seconds*1.7)*self.shimmer
        angle = self.angles + .012*sin(.89*seconds + .23)
        bent = angle + .006*np.cos(55*angle+seconds) + .018*np.sin(26*angle-.71*seconds)
        sun = np.maximum(.55*np.cos(41*bent-seconds*.35) + .38*np.sin(82*bent+1.8)
                         + .32*np.sin(180*bent+seconds*.59), 0)
        glow = self.scatter*np.take(11 + 47*sun, self.bearing, mode="clip")
        # Advect the broad phase and let smaller highlights follow a slower cross-current.
        wave = 31*np.exp(-((x-.003)/.043)**2) + 41*np.exp(-((x+.008)/.009)**2)
        brightness += (.15*sin(seconds*1.06)+.14)*self.gain*self.warp
        values = self.diffuse + glow + brightness*np.take(slope+wave, self.radius, mode="clip")
        light = np.clip(values, 0, 255).astype(np.uint8)
        rgb = cv2.LUT(cv2.cvtColor(light, cv2.COLOR_GRAY2RGB), self.colors)
        return Image.fromarray(cv2.resize(rgb, tuple(size), interpolation=cv2.INTER_CUBIC))


class Ripple:
    def __init__(self, size, title, motion, background):
        self.size = size
        bg, accent = _rgb(background), _rgb(motion["accent"])
        self.lines = []
        rows, start = layout(size, title, motion.get("label", ""))
        area = (max(row[6] for row in rows)/2, size[1]/2-start)
        self.surface = _Surface(size, bg, accent, tuple(v/min(size) for v in area))
        light, dark = sorted((_luminance(bg), _luminance(accent)), reverse=True)
        ink = accent if (light+.05)/(dark+.05) >= 5.5 else _ink(bg)
        for role, pieces, font, bounds, gap, top, width, height, y in rows:
            mask = Image.new("L", (width, height))
            draw = ImageDraw.Draw(mask)
            pos = 0
            for text, (left, _, right, _) in zip(pieces, bounds):
                draw.text((pos-left, -top), text, font=font, fill=255)
                pos += right-left+gap
            color = _mix(ink, _ink(bg), .18 if role == "serif" else .36)
            self.lines.append((mask, color, (size[0]-width)//2, start+y))

    def frame(self, seconds, duration):
        image = self.surface.sample(seconds, self.size)
        t = seconds / min(.84, duration*.44)
        for i, (mask, color, x, y) in enumerate(self.lines):
            p = _ease(t*1.4 - .4*i/max(1, len(self.lines)-1))
            if p < 1:
                mask = mask.point(lambda z: z*(.68+.32*p))
                y += round(min(self.size)*.027*(1-p))
            image.paste(color, (x,y,x+mask.width,y+mask.height), mask)
        return image
