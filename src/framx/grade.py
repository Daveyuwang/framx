"""Per-clip colour. Validate local Cube tables once, stage them under renderer-owned names."""
from functools import lru_cache
import hashlib
import io
from pathlib import Path
import re

import numpy as np

CONTROLS = {"brightness": (0, -1, 1), "contrast": (1, -1000, 1000), "saturation": (1, 0, 3), "gamma": (1, .1, 10)}  # as it is, least, most


def look(value, what):
    from .timeline import num
    if not isinstance(value, dict):
        raise ValueError(f"{what}: look needs brightness, contrast, saturation, gamma or lut.")
    unknown = set(value) - set(CONTROLS) - {"lut"}
    if unknown:
        raise ValueError(f"{what}: look takes brightness, contrast, saturation, gamma and lut. "
                         f"Remove {', '.join(sorted(unknown))}.")
    result = {name: num(v, f"{what} look {name}") for name, v in value.items() if name in CONTROLS}
    if "lut" in value:
        file = value["lut"]
        if not isinstance(file, str) or Path(file).suffix.lower() != ".cube":
            raise ValueError(f"{what}: use a local .cube path in look.lut.")
        result["lut"] = str(Path(file).expanduser().resolve())
    return result


def inspect(path):
    try:
        stat = Path(path).stat()
        if not Path(path).is_file():
            raise ValueError(f"look.lut needs a local .cube file. Got {path}.")
        return _inspect(path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    except OSError as error:
        raise ValueError(f"Cannot read look.lut {path}. {error.strerror}.") from None


@lru_cache(maxsize=64)
def _inspect(path, device, inode, size, mtime, ctime):
    # Store only the digest. Do not retain the table or its pixels between jobs.
    if size > 128*1024*1024:
        raise ValueError("Use a .cube file of at most 128 MiB.")
    data = Path(path).read_bytes()
    header = re.findall(rb"(?mi)^[ \t]*LUT_([13])D_SIZE[ \t]+(\d+)[ \t]*(?:#.*)?\r?$", data)
    if len(header) != 1:
        raise ValueError("look.lut needs one LUT_1D_SIZE or LUT_3D_SIZE in a .cube file.")
    dim, count = map(int, header[0])
    if not 2 <= count <= (128 if dim == 3 else 65536):
        raise ValueError(f"Unsupported {dim}D .cube size {count}.")
    body = re.sub(rb"(?mi)^[ \t]*(?:TITLE|DOMAIN_(?:MIN|MAX)|LUT_[13]D_(?:INPUT_RANGE|SIZE))\b[^\n]*", b"", data)
    try:
        if not body.strip():
            raise ValueError
        points = np.loadtxt(io.BytesIO(body), dtype=np.float32, ndmin=2)
        if points.shape != (count**dim, 3) or not np.isfinite(points).all():
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError(f"look.lut needs exactly {count**dim} finite RGB rows for this .cube size.") from None
    return {"kind":f"lut{dim}d", "sha256":hashlib.sha256(data).hexdigest()}


def _tones(look):
    """Brightness, contrast and gamma as a curve for the light of a video, and saturation for its two colour planes. FFmpeg's eq
    has the same curve, but it cuts off fractions: a picture without colour came out slightly green, and others darker."""
    b, c, s, g = (min(max(look.get(name, usual), least), most) for name, (usual, least, most) in CONTROLS.items())
    light = colour = "val"
    if (b, c, g) != (0, 1, 1):  # 255 and 128 count in 8 bits, whatever the picture has
        light = f"255*floor(maxval/235)*pow(max(0,{c:g}*(val/255/floor(maxval/235)-0.5)+0.5+{b:g}),1/{g:g})+0.5"
    if s != 1:
        colour = f"{s:g}*(val-128*floor(maxval/240))+128*floor(maxval/240)+0.5"
    return "" if light == colour else f"lutyuv=y='{light}':u='{colour}':v='{colour}'"


def filters(clip, tmp):
    settings = clip.get("look") or {}
    chain = [tones] if (tones := _tones(settings)) else []
    if file := settings.get("lut"):
        lut = clip["lut"]
        # Paths can contain quotes, commas, brackets or filter syntax. No supplied
        # bytes or path component ever enter the filtergraph.
        name = f"colour-{lut['sha256']}.cube"
        if tmp is not None:
            local = Path(tmp)/name
            if not local.is_file():
                data = Path(file).read_bytes()
                if hashlib.sha256(data).hexdigest() != lut["sha256"]:
                    raise ValueError("The .cube changed while preparing the edit. Read the source again.")
                local.write_bytes(data)
        chain.append(f"{lut['kind']}=file={name}")
    return ",".join(chain)
