"""Podcast title. The playhead reads a moving window of the mixed soundtrack."""
from math import cos, sin

from PIL import Image, ImageDraw

from . import media
from .kinetic import _ink, _mix, _rgb, _set

BARS = 81


def _window(seconds, duration):
    span = min(duration, 3.2)
    start = max(0, min(duration - span, seconds - span / 2))
    return start, span


def envelope(pcm, clip, fps, count, cancel):
    """Each bar measures the RMS of both channels over its own slice of time.

    Measure only inside this title, including when a preview starts partway in.
    """
    import numpy as np
    from .sound import RATE
    offset = clip.get("motion_offset", 0)
    duration = float((clip["frames"] + offset) / fps)
    origin = round(clip["start"] * RATE / fps)
    levels = np.empty((count, BARS), dtype=np.float32)
    last = None
    for i in range(count):
        media.check_cancel(cancel)
        start, span = _window(float((i + offset) / fps), duration)
        first = origin + round(start * RATE)
        if first == last:
            levels[i] = levels[i-1]
            continue
        last = first
        width = max(1, int(span * RATE / BARS))
        samples = pcm[first:first + width * BARS]
        if len(samples) < width * BARS:
            samples = np.pad(samples, ((0, width * BARS - len(samples)), (0, 0)))
        rms = np.sqrt(np.square(samples.reshape(BARS, -1)).mean(axis=1))
        levels[i] = np.minimum(1, np.log1p(30 * rms) / 2.5)
    return levels


def layout(size, title, label):
    w, h = size
    u = min(w, h)
    left = round(.08*w)
    width = w - 2*left
    for scale in (1, .88, .75, .62):
        rows = []
        y = 0
        for role, text, em, lines in [
            *([("label", label, .034, 1)] if label else []),
            ("headline", title[0], .134, 3),
            *(("detail", text, .05, 2) for text in title[1:]),
        ]:
            mark = round(.081*u) if role == "label" else 0
            for line, font in _set(text, role, width - mark, u * em * scale, lines):
                bounds = font.getbbox(line)
                rows.append((role, line, font, bounds, left + mark, round(y)))
                y += bounds[3] - bounds[1] + font.size * (.19 if role == "headline" else .36)
            y += u * scale * {"label": .042, "headline": .012, "detail": 0}[role]
        height = rows[-1][-1] + rows[-1][3][3] - rows[-1][3][1]
        if height <= .4*h:
            top = round(.28*h - height/2)
            return [(role, line, font, bounds, x, top + y) for role, line, font, bounds, x, y in rows]
    raise ValueError("Too many lines for this motion title. Shorten the copy or make a second card.")


def _clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


class Bars:
    def __init__(self, size, title, motion, background):
        w, h = size
        u = min(w, h)
        bg, accent = _rgb(background), _rgb(motion["accent"])
        ink = _ink(bg)
        self.base = Image.new("RGB", size, bg)
        self.ink = ink
        self.accent = _mix(accent, ink, .5) if max(abs(a-b) for a, b in zip(accent, bg)) < 72 else accent
        self.muted = _mix(bg, ink, .48)
        self.rail = _mix(bg, ink, .23)
        self.clock = _set("00:00", "label", w, .035*u, 1)[0][1]
        draw = ImageDraw.Draw(self.base)
        for role, line, font, (x0, y0, _, y1), x, y in layout(size, title, motion["label"]):
            if role == "label":
                mid = y + (y1-y0)/2
                for i, height in enumerate((.016,.035,.05,.025,.015)):
                    cx, r = round(.08*w + (.003 + .012*i)*u), round(u*height/2)
                    draw.line((cx, round(mid)-r, cx, round(mid)+r), self.accent, max(1,round(.007*u)))
            colour = ink if role == "headline" else _mix(bg, ink, .8)
            draw.text((x-x0, y-y0), line, colour, font=font)

    def frame(self, seconds, duration, levels=None):
        image = self.base.copy()
        draw = ImageDraw.Draw(image)
        w, h = image.size
        u = min(w, h)
        left = round(.08*w)
        width = w - 2*left
        tall = h >= 1.6*w
        mid = round((.565 if tall else .632)*h)
        amplitude = round(min(.112*h, .15*u))
        if levels is None:
            # Decorative motion only when no synchronization was requested.
            levels = [.12 + .8*abs(sin(i*.19-2*seconds)*cos(i*.68-3*seconds)) for i in range(BARS)]
        start, span = _window(seconds, duration)
        head = round(left + width*(seconds - start)/span)
        step = width/BARS
        for i, level in enumerate(levels):
            x = left + step*(i+.5)
            top = max(step*.27, float(level)*amplitude)
            draw.rounded_rectangle((round(x-.305*step), round(mid-top), round(x+.305*step), round(mid+top)),
                                   radius=round(.3*step), fill=self.accent if x <= head else self.muted)
        reach = amplitude + round(.022*u)
        draw.line((head, mid-reach, head, mid+reach), self.ink, max(1, round(.003*u)))
        y = round((.74 if tall else .88)*h)
        now, total = _clock(seconds), _clock(max(1, round(duration)))
        draw.text((left,y), now, self.ink, font=self.clock, anchor="lm")
        draw.text((w-left,y), total, self.ink, font=self.clock, anchor="rm")
        x = round(left + self.clock.getlength(total) + .035*u)
        playing = x + round((w-2*x)*seconds/duration)
        weight = max(1, round(.004*u))
        draw.line((x,y,w-x,y), self.rail, weight)
        draw.line((x,y,playing,y), self.accent, weight)
        r = max(1, round(.01*u))
        draw.ellipse((playing-r,y-r,playing+r,y+r), self.accent)
        return image
