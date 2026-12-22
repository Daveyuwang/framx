"""Bundled media and exclusive writes. Reading an example needs no rendering dependencies."""
from pathlib import Path
from tempfile import mkdtemp

SAMPLE = Path(__file__).with_name("sample")
MOVIE = SAMPLE / "mono.mp4"


def save_sample(data, suffix, path=None):
    """Keep requested samples outside the delivery unless given a specific new path."""
    if path is None or path == Path("auto"):
        path = Path(mkdtemp(prefix="framx-")) / ("preview" + suffix)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
    return str(path.resolve())
