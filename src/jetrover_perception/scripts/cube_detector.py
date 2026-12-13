#!/usr/bin/env python3
# 한글: 색 큐브 찾기 — RGB 영상에서 HSV 범위로 빨강/초록/파랑 영역을 찾고, 그 영역 depth 중앙값과
#       카메라 내부 파라미터로 3D 점을 만들어 TF로 target_frame(기본 base_footprint) 좌표로 바꿔
#       cubes/<색>(PointStamped)으로 낸다. 실기·Gazebo 토픽과 형식이 같다(color rgb8, depth 16UC1 mm,
#       depth가 color에 정렬됨 — 2026-10-14 bag에서 확인). 점은 카메라가 본 표면(보통 윗면) 위치다.
"""
Colour-cube detector: HSV blobs + aligned depth -> 3D points in target_frame.

Topics in: depth_cam/color/image_raw (rgb8), depth_cam/depth/image_raw (16UC1 mm, aligned
to colour), depth_cam/color/camera_info. Out: cubes/red|green|blue (geometry_msgs/PointStamped
in target_frame, the centre of the top face; point_method:=blob for the old blob centroid) and
cubes/debug (rgb8 with the blobs drawn).
The same topics exist on the robot and in Gazebo. The pure helpers (colour_masks,
largest_blob, blob_depth_m, pixel_to_point) are unit-tested without ROS.
"""
import math

import numpy as np

# HSV(OpenCV: H 0..179) 범위 — Gazebo 큐브는 순색이라 넉넉히 맞는다. 실기 큐브는 확인 후 조정.
# HSV ranges (OpenCV H is 0..179). Red wraps around 0, hence two ranges.
DEFAULT_RANGES = {
    # 위쪽 빨강은 155~179·채도 80부터: 실기 빨간 큐브가 아침 햇빛에서 H 중앙값 167·S 133(p5 96)으로 찍혀
    # 170·120 기준에 11 %만 통과, 검출 0~1건(2026-10-18). 0~10 쪽은 나무 바닥(주황)과 가까워 그대로.
    # Upper red widened to H 155-179, S >= 80: the real cube read H 167 / S 133 in morning
    # light and only 11 % passed 170/120. The 0-10 side stays strict (wooden floor ~ orange).
    'red': [((0, 120, 70), (10, 255, 255)), ((155, 80, 70), (179, 255, 255))],
    'green': [((40, 100, 50), (85, 255, 255))],
    'blue': [((100, 120, 50), (130, 255, 255))],
}


def colour_masks(rgb, ranges=DEFAULT_RANGES):
    """Return {colour: uint8 mask 0/255} for an RGB uint8 image. 한글: 색별 마스크."""
    import cv2
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    out = {}
    for name, rs in ranges.items():
        m = np.zeros(rgb.shape[:2], np.uint8)
        for lo, hi in rs:
            m |= cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        # 작은 점 잡음 제거 / remove speckles
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        out[name] = m
    return out


def largest_blob(mask, min_area):
    """Largest connected blob: (u, v, area, blob_mask) or None if none reaches min_area pixels."""
    import cv2
    n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return None
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    area = int(stats[k, cv2.CC_STAT_AREA])
    if area < min_area:
        return None
    return float(cents[k][0]), float(cents[k][1]), area, (labels == k)


def erode_blob(blob, px):
    """Blob shrunk by px pixels (edge pixels mix cube and floor depth); the blob itself if that empties it.
    한글: 가장자리 px 픽셀을 깎은 영역(가장자리는 큐브와 바닥 깊이가 섞인다). 다 지워지면 원래 영역."""
    if px <= 0:
        return blob
    import cv2
    inner = cv2.erode(blob.astype(np.uint8), np.ones((2 * px + 1, 2 * px + 1), np.uint8)).astype(bool)
    return inner if inner.sum() >= 5 else blob


def blob_depth_m(depth_mm, blob, max_depth_m, erode_px=2, min_valid_ratio=0.3, mad_k=3.0):
    """Robust depth (m) of the blob, or None.

    Edge pixels are eroded away, the blob is refused when fewer than min_valid_ratio of the remaining pixels
    have a depth in (0, max_depth_m) (holes / glare), and pixels farther than mad_k robust sigmas (1.4826 MAD,
    at least 2 mm) from the median are dropped before the final median.
    한글: 가장자리를 깎고, 유효 depth 비율이 min_valid_ratio 미만이면(구멍·반사) 거부, 중앙값에서 mad_k 시그마
    (MAD 기반, 최소 2 mm)보다 먼 값을 버린 뒤 중앙값.
    """
    inner = erode_blob(blob, erode_px)
    d = depth_mm[inner]
    d = d[(d > 0) & (d < max_depth_m * 1000.0)].astype(float)
    if d.size < 5 or d.size < min_valid_ratio * inner.sum():
        return None
    med = np.median(d)
    sigma = max(1.4826 * np.median(np.abs(d - med)), 2.0)
    d = d[np.abs(d - med) <= mad_k * sigma]
    return float(np.median(d)) / 1000.0


def yaw_quaternion(yaw):
    """(x, y, z, w) of a rotation by yaw about z. 한글: z축 회전 yaw의 쿼터니언."""
    return 0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0)


def pixel_to_point(u, v, z, k):
    """Back-project a pixel into the optical frame (x right, y down, z fwd); k: 3x3 row-major."""
    fx, cx, fy, cy = k[0], k[2], k[4], k[5]
    return ((u - cx) * z / fx, (v - cy) * z / fy, z)


def blob_points(depth_mm, blob, k, max_depth_m, max_points=600):
    """3D points (optical frame, N x 3) of the blob's valid depth pixels, subsampled to max_points.
    한글: 영역 안 유효 depth 픽셀의 3D 점(광학 좌표). 점이 많으면 일정 간격으로 줄인다."""
    vs, us = np.nonzero(blob & (depth_mm > 0) & (depth_mm < max_depth_m * 1000.0))
    if us.size == 0:
        return np.zeros((0, 3))
    if us.size > max_points:
        keep = np.linspace(0, us.size - 1, max_points).astype(int)
        us, vs = us[keep], vs[keep]
    z = depth_mm[vs, us].astype(float) / 1000.0
    return np.stack([(us - k[2]) * z / k[0], (vs - k[5]) * z / k[4], z], axis=1)


def top_face(points, band_m=0.006):
    """Points within band_m of the highest surface (95th percentile of z, robust to outliers).
    한글: 가장 높은 면(윗면)에서 6 mm 안쪽의 점만(깊이 잡음 약 2 mm). 옆면이 섞이면 각도가 틀어진다."""
    if len(points) == 0:
        return points
    return points[points[:, 2] >= np.percentile(points[:, 2], 95) - band_m]


def top_face_centre(points, min_points=20, band_m=0.006):
    """(x, y, z) centre of the top face from points in an upright frame (z up), or None if too few.

    The blob's pixel centroid also covers the side faces the camera sees, which pulled the point towards the
    camera by up to 7.6 mm at 0.38 m (Gazebo, docs/benchmarks/perception/cube_3d_sim_20261208.md); the top
    face alone is centred on the cube. 한글: 윗면 점들의 중심(옆면이 섞인 색 영역 중심은 카메라 쪽으로 최대 7.6 mm 끌렸다).
    """
    top = top_face(np.asarray(points, float), band_m)
    if len(top) < min_points:
        return None
    # Mid-range, not the mean: the band also keeps the upper rim of the near side face, which lies on the top
    # face's edge, so it moves the mean but not the extent. A square's extent is centred at any yaw.
    # 한글: 평균 대신 범위의 가운데 — 띠에 들어온 옆면 윗부분은 윗면 모서리 위라 범위는 그대로다(각도 무관).
    lo, hi = np.percentile(top[:, :2], 2, axis=0), np.percentile(top[:, :2], 98, axis=0)
    mid = (lo + hi) / 2.0
    return float(mid[0]), float(mid[1]), float(np.median(top[:, 2]))


def square_yaw(xy, min_points=30):
    """Yaw (rad, in [-pi/4, pi/4)) of the square edges seen as 2D points: the rotation whose
    axis-aligned bounding box has the least area. A square repeats every 90 deg, so this is
    the smallest turn that aligns the edges with the x axis. None if too few points.
    한글: 2D 점들을 감싸는 최소 면적 사각형의 각도. 정사각형은 90°마다 같아 −45°~45°만 의미가 있다."""
    xy = np.asarray(xy, float)
    if len(xy) < min_points:
        return None
    best_a, best_area = 0.0, None
    for a in np.radians(np.arange(-45.0, 45.0, 0.5)):
        c, s = math.cos(a), math.sin(a)
        r = xy @ np.array([[c, -s], [s, c]])       # rotate the points by +a (x' = x c + y s)
        area = float(np.ptp(r[:, 0]) * np.ptp(r[:, 1]))
        if best_area is None or area < best_area - 1e-12:
            best_a, best_area = a, area
    return best_a


def correct_pitch(y, z, pitch):
    """Rotate an optical-frame point (y down, z forward) so a camera pitched `pitch` rad
    further down than modelled maps into the model's optical frame.
    한글: 모델보다 더 숙인 카메라의 점을 모델 좌표로."""
    c, s = math.cos(pitch), math.sin(pitch)
    return y * c + z * s, -y * s + z * c


def main():
    import cv2
    import rclpy
    import tf2_geometry_msgs  # noqa: F401  (registers PointStamped with tf2)
    from cv_bridge import CvBridge
    from geometry_msgs.msg import PointStamped, PoseStamped
    from std_msgs.msg import Float64
    from scipy.spatial.transform import Rotation
    from rclpy.duration import Duration
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import CameraInfo, Image
    from tf2_ros import Buffer, TransformListener

    class CubeDetector(Node):
        def __init__(self):
            super().__init__('cube_detector')
            self.target = self.declare_parameter('target_frame', 'base_footprint').value
            self.min_area = int(self.declare_parameter('min_area_px', 60).value)
            self.max_depth = float(self.declare_parameter('max_depth_m', 1.2).value)
            self.max_dt = float(self.declare_parameter('max_color_depth_dt_s', 0.15).value)
            self.colours = list(self.declare_parameter('colours', ['red', 'green', 'blue']).value)
            # 깊이 잡음 필터(2026-12-08): 가장자리 깎기, 유효 픽셀 최소 비율 / depth filter: edge erosion, valid ratio
            self.erode_px = int(self.declare_parameter('depth_erode_px', 2).value)
            self.min_valid = float(self.declare_parameter('depth_min_valid_ratio', 0.3).value)
            self.bridge = CvBridge()
            self.k = None
            self.depth = None
            self.tf = Buffer()
            # 리스너를 별도 스레드로: 콜백 안에서 TF를 기다리는 동안 갱신이 멈추면
            # "미래 시각"으로 거부됐다(Gazebo, 2026-10-17)
            # node=None으로 리스너 전용 노드를 만든다: 이 노드(self)를 넘기면 뒤의 rclpy.spin()이
            # 노드를 메인 executor로 가져가 TF가 영상 콜백과 한 스레드에서 처리되고, 실기 30 Hz
            # 영상에 밀려 TF가 3~7 s 늦었다(2026-10-18, 시뮬레이션은 영상이 느려 드러나지 않음).
            # Own thread: waiting for TF inside the callback otherwise blocks the updates
            # it is waiting for. node=None gives the listener its own node: with self, the
            # later rclpy.spin() took the node back into the main executor and the TF fell
            # 3-7 s behind the 30 Hz camera on the robot.
            self.tf_listener = TransformListener(self.tf, None, spin_thread=True)
            # top_face (2026-12-14): centre of the top-face points; blob: the old pixel centroid at the blob depth.
            # 한글: top_face = 윗면 점 중심(기본), blob = 예전 방식(색 영역 무게중심 픽셀 + 깊이 중앙값).
            self.point_method = str(self.declare_parameter('point_method', 'top_face').value)
            self.tf_timeout = float(self.declare_parameter('tf_timeout_s', 0.3).value)
            self.max_tf_lag = float(self.declare_parameter('max_tf_lag_s', 3.0).value)
            # 카메라가 URDF 모델보다 아래로 더 숙인 각도(deg). 실기 바닥 평면 측정 7개 자세에서 +4.9°
            # (오차 rms 1°, docs/benchmarks/arm_floor_calib_20261018.md). 시뮬레이션은 0.
            # Extra downward pitch of the real camera vs the URDF (floor-plane fit, 7 poses).
            # 0 in sim.
            # 2026-12-06: the URDF camera mount itself is now calibrated (troubleshooting/068) -> keep 0 on
            # the robot too; passing the old 4.9 would correct twice. 한글: URDF 보정 후 실기도 0(4.9 넘기면 이중 보정).
            self.pitch_off = math.radians(
                float(self.declare_parameter('pitch_offset_deg', 0.0).value))
            self.latest_tf_uses = 0
            self.pubs = {c: self.create_publisher(PointStamped, f'cubes/{c}', 10)
                         for c in self.colours}
            # 큐브가 돌아간 각도(rad, target_frame의 x축 기준, −45°~45°): 손목을 큐브 면에 맞추는 데 쓴다
            # Cube yaw (rad, vs the target frame's x axis, -45..45 deg) to align the wrist.
            self.yaw_pubs = {c: self.create_publisher(Float64, f'cubes/{c}_yaw', 10)
                             for c in self.colours}
            # 위치+방향(PoseStamped): 방향을 잰 프레임에서만 낸다(방향 없는 자세를 내지 않는다).
            # Position + yaw, published only when the yaw was measured (no pose with a made-up orientation).
            self.pose_pubs = {c: self.create_publisher(PoseStamped, f'cubes/{c}_pose', 10)
                              for c in self.colours}
            self.debug = self.create_publisher(Image, 'cubes/debug', 2)
            self.create_subscription(CameraInfo, 'depth_cam/color/camera_info',
                                     lambda m: setattr(self, 'k', list(m.k)),
                                     qos_profile_sensor_data)
            self.create_subscription(Image, 'depth_cam/depth/image_raw', self.on_depth,
                                     qos_profile_sensor_data)
            self.create_subscription(Image, 'depth_cam/color/image_raw', self.on_color,
                                     qos_profile_sensor_data)
            self.get_logger().info(
                f'cube detector: {self.colours} -> cubes/<colour> in {self.target}')

        def get_tf(self, frame, stamp, t_img):
            """TransformStamped target <- frame at the image time, else latest TF (lag <= max)."""
            # 영상 시각의 TF가 없으면(시뮬레이션에서 TF가 영상보다 약 1.8 s 늦게 오기도 함, 2026-10-17)
            # 가장 최근 TF를 쓴다 —
            # 관찰 자세에 멈춰 있을 때 인식하므로 오차가 작다. max_tf_lag_s보다 오래된 TF는 쓰지 않는다.
            # Fall back to the latest TF (the arm is still at the viewing pose) unless it is
            # older than max_tf_lag_s.
            try:
                return self.tf.lookup_transform(self.target, frame, Time.from_msg(stamp),
                                                timeout=Duration(seconds=self.tf_timeout))
            except Exception as e:   # noqa: BLE001  (tf2 raises several exception types)
                first_error = e
            try:
                tr = self.tf.lookup_transform(self.target, frame, Time())
            except Exception as e:   # noqa: BLE001
                self.get_logger().warn(f'TF {frame} -> {self.target}: {first_error}; {e}',
                                       throttle_duration_sec=5.0)
                return None
            lag = t_img - (tr.header.stamp.sec + tr.header.stamp.nanosec * 1e-9)
            if lag > self.max_tf_lag:
                self.get_logger().warn(f'latest TF is {lag:.2f} s older than the image: skipped',
                                       throttle_duration_sec=5.0)
                return None
            self.latest_tf_uses += 1
            if self.latest_tf_uses % 100 == 1:
                self.get_logger().info(f'using the latest TF ({lag:.2f} s older than the image); '
                                       f'{self.latest_tf_uses} times so far')
            return tr

        def to_target(self, points_opt, tr):
            """Optical-frame points -> target_frame (pitch-corrected). 한글: 광학 좌표 점 → target_frame."""
            y, z = correct_pitch(points_opt[:, 1], points_opt[:, 2], self.pitch_off)
            pts = np.stack([points_opt[:, 0], y, z], axis=1)
            q, t = tr.transform.rotation, tr.transform.translation
            rot = Rotation.from_quat([q.x, q.y, q.z, q.w]).as_matrix()
            return pts @ rot.T + np.array([t.x, t.y, t.z])

        def cube_yaw(self, world):
            """Yaw of the cube's top face in target_frame, or None. 한글: 윗면 점으로 큐브 각도."""
            if len(world) < 30:
                return None
            return square_yaw(top_face(world)[:, :2])

        def on_depth(self, m):
            self.depth = m

        def on_color(self, m):
            if self.k is None or self.depth is None:
                return
            # Aligned depth and color must refer to the same optical frame.
            # 한글: 정합 깊이와 컬러 영상은 같은 광학 프레임이어야 한다.
            if not m.header.frame_id or self.depth.header.frame_id != m.header.frame_id:
                self.get_logger().warn('depth and colour frames differ: not aligned', throttle_duration_sec=5.0)
                return
            t_c = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
            t_d = self.depth.header.stamp.sec + self.depth.header.stamp.nanosec * 1e-9
            if abs(t_c - t_d) > self.max_dt:
                return
            rgb = self.bridge.imgmsg_to_cv2(m, 'rgb8')
            depth = self.bridge.imgmsg_to_cv2(self.depth, 'passthrough')
            if depth.shape[:2] != rgb.shape[:2]:
                self.get_logger().warn('depth and colour sizes differ: not aligned',
                                       throttle_duration_sec=5.0)
                return
            dbg = rgb.copy()
            masks = colour_masks(rgb, {c: DEFAULT_RANGES[c] for c in self.colours})
            for c, mask in masks.items():
                blob = largest_blob(mask, self.min_area)
                if blob is None:
                    continue
                u, v, area, bm = blob
                z = blob_depth_m(depth, bm, self.max_depth, self.erode_px, self.min_valid)
                if z is None:
                    continue
                x, y, z = pixel_to_point(u, v, z, self.k)
                y, z = correct_pitch(y, z, self.pitch_off)
                tr = self.get_tf(m.header.frame_id, m.header.stamp, t_c)
                if tr is None:
                    continue
                p = PointStamped()
                p.header = m.header
                p.point.x, p.point.y, p.point.z = x, y, z
                q = tf2_geometry_msgs.do_transform_point(p, tr)
                pts = blob_points(depth, bm, self.k, self.max_depth)
                world = self.to_target(pts, tr) if len(pts) else pts
                if self.point_method == 'top_face' and len(world):
                    centre = top_face_centre(world)
                    if centre is not None:
                        q.point.x, q.point.y, q.point.z = centre
                self.pubs[c].publish(q)
                yaw = self.cube_yaw(world)
                if yaw is not None:
                    self.yaw_pubs[c].publish(Float64(data=float(yaw)))
                    pose = PoseStamped()
                    pose.header = q.header
                    pose.pose.position = q.point
                    o = pose.pose.orientation
                    o.x, o.y, o.z, o.w = yaw_quaternion(float(yaw))
                    self.pose_pubs[c].publish(pose)
                cv2.circle(dbg, (int(u), int(v)), 6, (255, 255, 255), 2)
                yaw_txt = '' if yaw is None else f' {math.degrees(yaw):+.0f}d'
                label = f'{c} {q.point.x:.3f},{q.point.y:.3f}{yaw_txt}'
                cv2.putText(dbg, label, (int(u) + 8, int(v)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            out = self.bridge.cv2_to_imgmsg(dbg, 'rgb8')
            out.header = m.header
            self.debug.publish(out)

    rclpy.init()
    rclpy.spin(CubeDetector())


if __name__ == '__main__':
    main()
