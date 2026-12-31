"""把 Game QA 报告中的画面制成轻量预览，不改动原报告。"""
import argparse
import hashlib
import io
import json
from pathlib import Path

from PIL import Image


def groups(report, all_frames):
    marks = json.loads(report.read_text(encoding="utf-8"))["marks"]
    shots, clips = [], []
    for mark in marks.values():
        files = mark["files"]
        if mark["kind"] == "clip":
            if not all_frames and len(files) > 6:
                files = [files[round(i * (len(files) - 1) / 5)] for i in range(6)]
            clips.append(files)
        else:
            shots.extend(files)
    for batch in [shots, *clips]:
        for i in range(0, len(batch), 6):
            paths = [(report.parent / f).resolve() for f in batch[i:i + 6]]
            if any(not p.is_relative_to(report.parent) for p in paths):
                raise ValueError("截图路径超出报告目录")
            yield paths


def render(paths, crop):
    if crop:
        x, y, w, h = crop
        with Image.open(paths[0]) as src:
            if min(x, y) < 0 or min(w, h) <= 0 or x + w > src.width or y + h > src.height:
                raise ValueError(f"裁剪区域超出原图或为空（原图 {src.width}×{src.height}）")
            return src.crop((x, y, x + w, y + h))

    cols = 1 if len(paths) <= 2 else 2
    rows = (len(paths) + cols - 1) // cols
    gap = 4
    box = ((960 - gap * (cols - 1)) // cols, (960 - gap * (rows - 1)) // rows)
    images = []
    for path in paths:
        with Image.open(path) as src:
            src.thumbnail(box, Image.Resampling.LANCZOS)
            images.append(src.convert("RGB"))
    w, h = max(i.width for i in images), max(i.height for i in images)
    sheet = Image.new("RGB", ((w + gap) * cols - gap, (h + gap) * rows - gap))
    for i, image in enumerate(images):
        sheet.paste(image, (i % cols * (w + gap), i // cols * (h + gap)))
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="报告目录、result.json 或单张图片")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    mode.add_argument("--all-frames", action="store_true", help="录像逐帧拼图")
    args = parser.parse_args()
    source = args.source.resolve()
    if source.is_dir():
        source = source / "result.json"
    if source.name == "result.json":
        if args.crop:
            parser.error("裁剪时请传入单张原图")
        batches = groups(source, args.all_frames)
    else:
        batches = [[source]]

    cache = Path.home() / "Library/Caches/game-qa/previews"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    count = 0
    for paths in batches:
        image = render(paths, args.crop)
        buf = io.BytesIO()
        image.save(buf, "PNG" if args.crop else "JPEG", quality=75, optimize=True)
        data = buf.getvalue()
        # 相同画面给出同一路径，避免在会话内重复看图。
        target = cache / (hashlib.sha256(data).hexdigest() + (".png" if args.crop else ".jpg"))
        if not target.exists():
            target.write_bytes(data)
        print(target)
        print("  " + " | ".join(str(p.relative_to(source.parent)) for p in paths))
        count += 1
    if not count:
        print("报告没有可预览的画面，请检查 result.json 中的执行结果。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
