#!/usr/bin/env python3
# 한글: Gazebo용 AprilTag 36h11 모형 SDF 생성·배치(체크리스트 10, 시뮬레이션 전용). 텍스처 파일 없이 흰 판 위에 검은 칸을
#       얇은 상자로 올린다(가로로 이어진 칸은 하나로 합침). 모형 원점 = 태그 중심, 모형 +x = 태그면 법선(태그 z), 판 아래 기둥.
"""AprilTag 36h11 fixture for Gazebo (checklist 10, sim only): white plate + black cells as thin boxes, on a post.

Model origin = tag centre, model +x = the tag face normal (tag z), model +z = tag up (tag y), so tag x = model +y.
  python3 tools/sim/apriltag_fixture.py --id 0 --size 0.10 > /tmp/tag0.sdf
  python3 tools/sim/apriltag_fixture.py --id 0 --spawn 1.0 1.85 0.16 -1.5708   # needs a running world
"""
import argparse
import subprocess
import tempfile

import cv2

WORLD = 'jetrover_room'


def tag_bits(tag_id):
    """8x8 cells (black border included), 1 = white. / 테두리 포함 8x8 칸, 1 = 흰색."""
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    return (cv2.aruco.drawMarker(d, tag_id, 8, borderBits=1) > 0).astype(int)


def runs(row):
    """[(start, length)] of consecutive black cells in a row. / 한 줄의 연속 검은 칸."""
    out, start = [], None
    for i, v in enumerate(list(row) + [1]):
        if v == 0 and start is None:
            start = i
        elif v != 0 and start is not None:
            out.append((start, i - start))
            start = None
    return out


def tag_sdf(tag_id, size=0.10, quiet_cells=2.0, name=None, centre_height=0.16):
    """SDF text of the fixture. size = black square edge (m). / 검은 사각형 한 변이 size.

    quiet_cells: white margin in cells. OpenCV aruco found nothing with a 1-cell margin (any background) and
    needs >= 1.5 (2026-12-16, test_quiet_zone_needs_more_than_one_cell). 한글: 흰 여백 1칸이면 검출 0, 1.5칸 이상 필요.
    """
    cell = size / 8.0
    plate = size + 2 * quiet_cells * cell
    thick = 0.004
    name = name or f'apriltag_{tag_id}'
    white = ('<material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse>'
             '<emissive>0.6 0.6 0.6 1</emissive></material>')
    black = '<material><ambient>0 0 0 1</ambient><diffuse>0 0 0 1</diffuse><specular>0 0 0 1</specular></material>'
    vis = [f'<visual name="plate"><pose>{-thick / 2:.4f} 0 0 0 0 0</pose><geometry><box><size>{thick} {plate:.4f} '
           f'{plate:.4f}</size></box></geometry>{white}</visual>']
    bits = tag_bits(tag_id)
    for r in range(8):
        for c0, n in runs(bits[r]):
            # tag x (image right) = model +y; image row 0 = top / 영상 오른쪽 = 모형 +y, 0행 = 위
            y = (c0 + n / 2.0 - 4.0) * cell
            z = (4.0 - (r + 0.5)) * cell
            vis.append(f'<visual name="c{r}_{c0}"><pose>0.0005 {y:.5f} {z:.5f} 0 0 0</pose><geometry><box>'
                       f'<size>0.001 {n * cell:.5f} {cell:.5f}</size></box></geometry>{black}</visual>')
    post_h = centre_height - plate / 2
    post = ''
    if post_h > 0.01:
        post = (f'<collision name="post_c"><pose>-0.02 0 {-(plate / 2 + post_h / 2):.4f} 0 0 0</pose><geometry><box>'
                f'<size>0.02 0.02 {post_h:.4f}</size></box></geometry></collision>'
                f'<visual name="post"><pose>-0.02 0 {-(plate / 2 + post_h / 2):.4f} 0 0 0</pose><geometry><box>'
                f'<size>0.02 0.02 {post_h:.4f}</size></box></geometry></visual>')
    return (f'<?xml version="1.0"?>\n<sdf version="1.9"><model name="{name}"><static>true</static><link name="link">'
            f'<collision name="plate_c"><pose>{-thick / 2:.4f} 0 0 0 0 0</pose><geometry><box><size>{thick} '
            f'{plate:.4f} {plate:.4f}</size></box></geometry></collision>{post}{"".join(vis)}</link></model></sdf>\n')


def spawn(tag_id, size, x, y, z, yaw, name=None):
    """Create the model in the running world at (x, y, z, yaw); z = tag centre height. / 실행 중 월드에 배치."""
    name = name or f'apriltag_{tag_id}'
    with tempfile.NamedTemporaryFile('w', suffix='.sdf', delete=False) as f:
        f.write(tag_sdf(tag_id, size, name=name, centre_height=z))
    subprocess.run(['ros2', 'run', 'ros_gz_sim', 'create', '-world', WORLD, '-file', f.name, '-name', name,
                    '-x', str(x), '-y', str(y), '-z', str(z), '-Y', str(yaw)], check=True, capture_output=True,
                   timeout=60)
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--id', type=int, default=0)
    ap.add_argument('--size', type=float, default=0.10)
    ap.add_argument('--spawn', nargs=4, type=float, metavar=('X', 'Y', 'Z', 'YAW'))
    args = ap.parse_args()
    if args.spawn:
        print(spawn(args.id, args.size, *args.spawn))
    else:
        print(tag_sdf(args.id, args.size), end='')


if __name__ == '__main__':
    main()
