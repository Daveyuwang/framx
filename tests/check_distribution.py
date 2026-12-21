"""Compare the built wheel and source archive with the runtime files in this checkout."""
from pathlib import Path
import sys
from tarfile import open as tar_open
from zipfile import ZipFile


def check(folder: Path):
    root = Path(__file__).resolve().parents[1] / "src"
    package = root / "framx"
    expected = {p.relative_to(root).as_posix(): p.read_bytes() for p in package.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")}
    wheel, = folder.glob("*.whl")
    source, = folder.glob("*.tar.gz")
    with ZipFile(wheel) as whl, tar_open(source, "r:gz") as tar:
        names = {path.split("/src/", 1)[1]: path for path in tar.getnames() if "/src/framx/" in path}
        for name, data in sorted(expected.items()):
            if name not in names or tar.extractfile(names[name]).read() != data:
                raise SystemExit(f"Missing or changed in {source.name}: {name}")
            if name not in whl.namelist() or whl.read(name) != data:
                raise SystemExit(f"Missing or changed in {wheel.name}: {name}")
    print(f"All {len(expected)} runtime files match in the wheel and source distribution.")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
