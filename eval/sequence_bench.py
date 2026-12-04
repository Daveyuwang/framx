"""Compare reading an RGBA frame sequence directly with preparing a video intermediate.

Run with the project's Python. All paths use the bundled FFmpeg and the same compositing
graph and delivery encoder. Times exclude creation of the source PNGs, common to every path.
"""
import json
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import median

import numpy as np

from framx.media import ffmpeg


WIDTH, HEIGHT, FRAMES, FPS = 1280, 720, 60, 30


def chart(k):
    image = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
    for i, color in enumerate([(255, 181, 55), (26, 180, 217), (155, 95, 210)]):
        x = 100 + i * 330
        height = 80 + (k * (i + 4)) % 360
        image[550 - height:550, x:x + 240] = [*color, 255]
    # A moving translucency ramp exposes codecs that round or discard partial alpha.
    x = 5 * k
    image[580:630, x:x + 256, :3] = [255, 90, 30]
    image[580:630, x:x + 256, 3] = np.arange(256, dtype=np.uint8)
    return image


def compare_frames(ff, args):
    count = alpha_max = alpha_wrong = rgb_max = rgb_error = rgb_values = 0
    with subprocess.Popen(ff + args + ["-f", "rawvideo", "-pix_fmt", "rgba", "-"], stdout=subprocess.PIPE) as proc:
        while raw := proc.stdout.read(WIDTH * HEIGHT * 4):
            got = np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 4)
            want = chart(count)
            delta = np.abs(got.astype(np.int16) - want)
            alpha_max = max(alpha_max, int(delta[:, :, 3].max()))
            alpha_wrong += int(np.count_nonzero(delta[:, :, 3]))
            visible = delta[want[:, :, 3] > 0, :3]
            rgb_max = max(rgb_max, int(visible.max()))
            rgb_error += int(visible.sum())
            rgb_values += visible.size
            count += 1
        if proc.wait() or count != FRAMES:
            raise RuntimeError(f"decoded {count} of {FRAMES} frames from {args}")
    return {"frames": count, "alpha_max_error": alpha_max, "alpha_wrong_pixels": alpha_wrong,
            "visible_rgb_max_error": rgb_max, "visible_rgb_mae": round(rgb_error / rgb_values, 3)}


def main():
    ff = [ffmpeg(), "-hide_banner", "-v", "error", "-y"]
    size = f"{WIDTH}x{HEIGHT}"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pattern = str(root / "frame-%04d.png")
        with subprocess.Popen(ff + ["-f", "rawvideo", "-pixel_format", "rgba", "-video_size", size,
                                    "-framerate", str(FPS), "-i", "-", "-start_number", "0", pattern],
                              stdin=subprocess.PIPE) as proc:
            for k in range(FRAMES):
                proc.stdin.write(chart(k).tobytes())
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("could not create the PNG sequence")
        direct = ["-framerate", str(FPS), "-start_number", "0", "-i", pattern]
        paths = {"image2": direct}
        results = {"image2": {"prepare_s": 0, "additional_bytes": 0}}
        webp = str(root / "frame-%04d.webp")
        t = time.perf_counter()
        subprocess.run(ff + direct + ["-c:v", "libwebp", "-lossless", "1", "-start_number", "0", webp], check=True)
        results["image2_webp"] = {"prepare_s": round(time.perf_counter() - t, 3),
                                  "additional_bytes": sum(p.stat().st_size for p in root.glob("*.webp"))}
        paths["image2_webp"] = ["-framerate", str(FPS), "-start_number", "0", "-i", webp]
        intermediates = {
            "ffv1.mkv": ["-c:v", "ffv1", "-level", "3", "-g", "1", "-pix_fmt", "bgra"],
            "prores4444.mov": ["-c:v", "prores_ks", "-profile:v", "4", "-alpha_bits", "16", "-pix_fmt", "yuva444p10le"],
            "h264.mp4": ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p"],
        }
        for name, opts in intermediates.items():
            path = root / name
            t = time.perf_counter()
            subprocess.run(ff + direct + opts + [str(path)], check=True)
            results[name] = {"prepare_s": round(time.perf_counter() - t, 3), "additional_bytes": path.stat().st_size}
            paths[name] = ["-i", str(path)]
        for name, args in paths.items():
            results[name].update(compare_frames(ff, args))
        graph = "[0:v]format=rgba[bg];[1:v]format=rgba[fg];[bg][fg]overlay=format=rgb,format=yuv420p"
        names = list(paths)
        times = {name: [] for name in names}
        for round_ in range(3):
            for name in names[round_:] + names[:round_]:
                t = time.perf_counter()
                subprocess.run(ff + ["-f", "lavfi", "-i", f"color=c=navy:s={size}:r={FPS}:d={FRAMES/FPS}",
                                     *paths[name], "-filter_complex", graph, "-frames:v", str(FRAMES),
                                     "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-f", "null", "-"], check=True)
                times[name].append(time.perf_counter() - t)
        for name in names:
            results[name]["render_s_median"] = round(median(times[name]), 3)
        print(json.dumps({"ffmpeg": subprocess.check_output([ffmpeg(), "-version"], text=True).splitlines()[0],
                          "size": size, "fps": FPS, "source_png_bytes": sum(p.stat().st_size for p in root.glob("*.png")),
                          "inputs": results}, indent=2))


if __name__ == "__main__":
    main()
