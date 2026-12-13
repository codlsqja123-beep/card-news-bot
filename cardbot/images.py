"""디자이너가 만든 이미지를 인스타 규격으로 맞춘다.

- JPEG(sRGB)로 변환, 가로 최대 1440px
- 인스타 허용 비율(세로 4:5 ~ 가로 1.91:1)을 벗어나면 잘라내지 않고 여백을 붙인다
- 캐러셀은 첫 장 비율로 나머지가 잘리므로 모든 장을 첫 장 비율에 맞춘다
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

MIN_RATIO, MAX_RATIO = 4 / 5, 1.91   # 가로/세로
MAX_WIDTH = 1440


def _edge_color(img: Image.Image) -> tuple[int, int, int]:
    """여백 색: 테두리 픽셀 평균 (흰 배경 디자인이면 흰색, 어두우면 어두운색)."""
    small = img.resize((32, 32))
    px = [small.getpixel((x, y)) for x in range(32) for y in (0, 31)] + \
         [small.getpixel((x, y)) for y in range(32) for x in (0, 31)]
    return tuple(sum(p[i] for p in px) // len(px) for i in range(3))


def _pad_to_ratio(img: Image.Image, ratio: float) -> Image.Image:
    w, h = img.size
    if abs(w / h - ratio) < 0.01:
        return img
    if w / h > ratio:          # 너무 넓음 → 위아래 여백
        new_w, new_h = w, round(w / ratio)
    else:                      # 너무 김 → 좌우 여백
        new_w, new_h = round(h * ratio), h
    canvas = Image.new("RGB", (new_w, new_h), _edge_color(img))
    canvas.paste(img, ((new_w - w) // 2, (new_h - h) // 2))
    return canvas


def normalize_images(sources: list[Path], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    imgs = [ImageOps.exif_transpose(Image.open(p)).convert("RGB") for p in sources]
    first = imgs[0].width / imgs[0].height
    ratio = min(max(first, MIN_RATIO), MAX_RATIO)
    out = []
    for n, img in enumerate(imgs, start=1):
        img = _pad_to_ratio(img, ratio)
        if img.width > MAX_WIDTH:
            img = img.resize((MAX_WIDTH, round(img.height * MAX_WIDTH / img.width)), Image.LANCZOS)
        path = out_dir / f"{n:02d}.jpg"
        img.save(path, "JPEG", quality=93, optimize=True)
        out.append(path)
    return out


def prepare_photos(sources: list[Path], out_dir: Path, max_side: int = 2160) -> list[Path]:
    """사진 카드 배경용: 회전 정보 반영, RGB JPEG, 긴 변 2160px 이하 (비율은 그대로, 자르기는 렌더링 때)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for n, p in enumerate(sources, start=1):
        img = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        img.thumbnail((max_side, max_side), Image.LANCZOS)
        path = out_dir / f"{n:02d}.jpg"
        img.save(path, "JPEG", quality=92)
        out.append(path)
    return out
