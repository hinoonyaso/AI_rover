#!/usr/bin/env python3
# 한글: 실영상 점검 시험용 인쇄물(A4 PDF) 생성 — 게이지(정상 3.2 bar·이상 7.5 bar), 밸브(열림·닫힘).
#       Gazebo·합성 시험과 같은 그림(inspection_synthetic)을 흰 배경·잡음 없이 실제 크기로 그린다.
#       100 % 배율로 인쇄하고 5 cm 눈금자로 확인한다. 로봇 동작 없음.
"""Printable gauge / valve targets for the real-camera inspection test (A4 PDF, print at 100 %).

  python3 tools/perception/make_inspection_printouts.py OUT_DIR

Same drawings as the synthetic / Gazebo tests (inspection_synthetic.gauge_image / valve_image) on a white
page without noise. Sizes match what the judges saw in Gazebo from the home-pose camera at ~0.45 m: dial
diameter 15 cm (Gazebo radius 74 px), valve 20 cm wide. Each page has a 5 cm scale bar to check the print.
"""
import argparse
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / 'src/jetrover_perception/scripts'))
import inspection_stations  # noqa: E402
import inspection_synthetic as syn  # noqa: E402

DPI = 300
A4_MM = (210, 297)
PX_PER_MM = DPI / 25.4
FONT = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'


def mm(v):
    return int(round(v * PX_PER_MM))


def draw_on_white(fn, w_px, h_px, **kw):
    """Call a synthetic drawing function on a white canvas of the given size, no noise. / 흰 바탕에 그리기."""
    old = syn.W, syn.H, syn._background
    syn.W, syn.H = w_px, h_px
    syn._background = lambda rng: np.full((h_px, w_px, 3), 255, np.uint8)
    try:
        img, truth = fn(rng=np.random.default_rng(0), jitter=0, light=1.0, blur=0.0, noise=0.0, **kw)
    finally:
        syn.W, syn.H, syn._background = old
    return img, truth


def page(img_rgb, title, note, landscape=False):
    """A4 page with the drawing centred, a title, a note and a 5 cm scale bar. / A4 한 장."""
    wmm, hmm = (A4_MM[1], A4_MM[0]) if landscape else A4_MM
    pg = Image.new('RGB', (mm(wmm), mm(hmm)), 'white')
    art = Image.fromarray(img_rgb)
    pg.paste(art, ((pg.width - art.width) // 2, (pg.height - art.height) // 2))
    d = ImageDraw.Draw(pg)
    try:
        big, small = ImageFont.truetype(FONT, mm(7)), ImageFont.truetype(FONT, mm(4))
    except OSError:
        big = small = ImageFont.load_default()
    d.text((mm(12), mm(8)), title, fill='black', font=big)
    d.text((mm(12), pg.height - mm(16)), note, fill='black', font=small)
    x0, y0 = pg.width - mm(12) - mm(50), mm(20)
    d.rectangle([x0, y0, x0 + mm(50), y0 + mm(2)], fill='black')
    for k in range(6):
        d.line([x0 + mm(10 * k), y0 - mm(2), x0 + mm(10 * k), y0 + mm(2)], fill='black', width=3)
    d.text((x0, y0 - mm(8)), '5 cm (100 % 인쇄 확인)', fill='black', font=small)
    return pg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('out')
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    reg = inspection_stations.load()                    # {id: station}
    gcfg, vcfg = reg['gauge_a']['gauge'], reg['valve_a']['valve']
    pages = []
    # Draw at the synthetic test scale (dial r 80 px, valve 200 px), then enlarge to the physical size, so line
    # widths (bezel, ticks, lever) keep the proportions the judges were tested with (a fixed 6 px bezel drawn at
    # print resolution was almost invisible). 한글: 합성 시험 크기로 그린 뒤 확대 — 테두리·눈금 굵기 비율 유지.
    r_mm, side_px = 75.0, 200                   # dial radius 7.5 cm / 눈금판 반지름
    for value, label in ((3.2, '정상'), (7.5, '이상')):
        img, _ = draw_on_white(syn.gauge_image, side_px, side_px, value=value, cfg=gcfg,
                               roi=(0, 0, side_px, side_px), radius=80.0)
        img = cv2.resize(img, (mm(side_px * r_mm / 80),) * 2, interpolation=cv2.INTER_CUBIC)
        lo, hi = gcfg['normal_range']
        pages.append(page(img, f'게이지 {value} bar — {label}',
                          f'정상 범위 {lo}~{hi} bar. 눈금판이 카메라를 정면으로 보게, 홈 자세 카메라에서 약 45 cm.'))
    v_mm, size_px = 200.0, 200                  # valve width 20 cm / 밸브 폭
    for angle, label in ((0.0, '열림(정상)'), (90.0, '닫힘(이상)')):
        w_px, h_px = size_px + 20, int(size_px * 0.9) + 20
        img, _ = draw_on_white(syn.valve_image, w_px, h_px, handle_to_pipe_deg=angle, cfg=vcfg,
                               roi=(0, 0, w_px, h_px), size=size_px)
        k = v_mm / size_px
        img = cv2.resize(img, (mm(w_px * k), mm(h_px * k)), interpolation=cv2.INTER_CUBIC)
        pages.append(page(img, f'밸브 — {label}',
                          '배관이 영상에서 수평이 되게. 홈 자세 카메라에서 약 45 cm.', landscape=True))
    pdf = out / 'inspection_printouts_a4.pdf'
    pages[0].save(pdf, save_all=True, append_images=pages[1:], resolution=DPI)
    for i, p in enumerate(pages):
        p.resize((p.width // 4, p.height // 4)).save(out / f'preview_{i + 1}.png')
    print(pdf, f'{len(pages)} pages; dial diameter {2 * r_mm / 10:.1f} cm, valve width {v_mm / 10:.1f} cm')
    return 0


if __name__ == '__main__':
    sys.exit(main())
