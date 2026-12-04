"""Compare a ten-minute picture edit and its last two seconds using the production preview path.

Run with framx's Python and a source video at least ten minutes long. The edit uses a 320x240
30 fps output, a caption near the end and a muted source to isolate picture decoding.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from framx import render
from framx.media import ffmpeg, probe


def pixel_hash(ff, path, start):
    pixels = subprocess.check_output([ff, "-v", "error", "-ss", str(start), "-i", str(path), "-an",
                                      "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"])
    if len(pixels) != 60 * 320 * 240 * 3 // 2:
        raise RuntimeError("expected sixty 320x240 frames")
    return hashlib.sha256(pixels).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = str(args.source.resolve())
    if probe(source)["duration"] < 600:
        parser.error("source needs at least 600 seconds of video")
    ff = ffmpeg()
    tl = {"size": "320x240", "fps": 30, "video": [{"source": source, "out": 600, "mute": True, "focus": [0.5, 0.5]}],
          "overlays": [{"text": "Revised ending", "start": 598.5, "end": 599.5, "position": "center"}]}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        wrapper = root / "logged-ffmpeg"
        wrapper.write_text('#!/bin/sh\nexport FFREPORT="file=${FRAMX_BENCH_LOG}/ffmpeg-$$.log:level=40"\n'
                           + "exec " + shlex.quote(ff) + ' "$@"\n')
        wrapper.chmod(0o700)
        os.environ.update(IMAGEIO_FFMPEG_EXE=str(wrapper), FRAMX_CACHE=str(root / "cache"), FRAMX_DATA=str(root / "data"))
        results = {}
        for name, first in (("full", 0), ("last_two_seconds", 17940)):
            logs = root / name
            logs.mkdir()
            os.environ["FRAMX_BENCH_LOG"] = str(logs)
            path = root / f"{name}.mov"
            start = time.perf_counter()
            render.render_timeline(tl, path, preview_frames=[first, 18000], use_defaults=False)
            seconds = time.perf_counter() - start
            packets = frames = 0
            for log in logs.glob("*.log"):
                active = False
                for line in log.read_text(errors="replace").splitlines():
                    if "Input file #" in line:
                        active = f"({source}):" in line
                    if active and (m := re.search(r"Input stream #[0-9:]+ \(video\): \d+ packets read \((\d+) bytes\); (\d+) frames decoded", line)):
                        packets += int(m[1])
                        frames += int(m[2])
            if not frames:
                raise RuntimeError("FFmpeg did not report its source decoder counters")
            results[name] = {"wall_s": round(seconds, 3), "source_video_packet_bytes": packets, "source_frames_decoded": frames,
                             "tail_yuv420p_sha256": pixel_hash(ff, path, 598 if first == 0 else 0)}
            print(json.dumps({name: results[name]}), flush=True)
        if results["full"]["tail_yuv420p_sha256"] != results["last_two_seconds"]["tail_yuv420p_sha256"]:
            raise RuntimeError("preview pixels differ from the full render")


if __name__ == "__main__":
    main()
