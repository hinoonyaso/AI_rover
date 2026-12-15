#!/usr/bin/env python3
# 한글: AprilTag 36h11 검출 → 태그 자세(PnP) → TF `카메라 optical 프레임 → tag_<id>` (prd/apriltag-alignment.md 10.1·10.2).
#       OpenCV aruco(4.6, 추가 설치 없음)만 쓴다. 가장 최근 영상만 처리하고 max_rate_hz로 처리 빈도를 제한한다.
"""AprilTag 36h11 detector: colour image + camera_info -> TF camera_optical -> tag_<id> (checklist 10).

Tag frame (same as apriltag_ros): origin at the tag centre, x to the right and y up as seen when facing the
tag, z out of the tag face (towards the camera that sees it). tag_size is the edge of the black square.
Parameters: image_topic, camera_info_topic, tag_size_m (0.10), tag_sizes (per-id override "id:size,..."),
max_rate_hz (15), min_side_px (12, smaller detections are dropped), frame_prefix ('tag_').
Also publishes `apriltag/detections` (vision_msgs/Detection3DArray, class_id = tag id, pose in the camera frame).
"""
import math

import cv2
import numpy as np

DICT = cv2.aruco.DICT_APRILTAG_36h11


def make_detector():
    """(dictionary, parameters) for cv2.aruco.detectMarkers (OpenCV 4.6 API). / 사전·검출 파라미터."""
    dictionary = cv2.aruco.getPredefinedDictionary(DICT)
    params = cv2.aruco.DetectorParameters_create()
    # Sub-pixel corners: the pose accuracy depends on them. / 모서리 서브픽셀 보정(자세 정확도)
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.cornerRefinementWinSize = 5
    params.cornerRefinementMaxIterations = 50
    params.cornerRefinementMinAccuracy = 0.01
    return dictionary, params


def detect(gray, detector, min_side_px=12.0):
    """[(id, corners 4x2 float)] in aruco order (top-left, top-right, bottom-right, bottom-left of the tag).

    한글: 태그 id와 네 모서리(태그 기준 왼위·오른위·오른아래·왼아래). 한 변이 min_side_px보다 작으면 버린다.
    """
    dictionary, params = detector
    corners, ids, _ = cv2.aruco.detectMarkers(gray, dictionary, parameters=params)
    out = []
    if ids is None:
        return out
    for c, i in zip(corners, ids.flatten()):
        c = c.reshape(4, 2).astype(np.float64)
        side = min(np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4))
        if side >= min_side_px:
            out.append((int(i), refine_corners(gray, c)))
    return out


def _bilinear(gray, xs, ys):
    """Bilinear samples of a float image at (xs, ys); points outside are clamped to the border."""
    h, w = gray.shape
    xs = np.clip(xs, 0, w - 1.001)
    ys = np.clip(ys, 0, h - 1.001)
    x0, y0 = np.floor(xs).astype(int), np.floor(ys).astype(int)
    fx, fy = xs - x0, ys - y0
    return (gray[y0, x0] * (1 - fx) * (1 - fy) + gray[y0, x0 + 1] * fx * (1 - fy) +
            gray[y0 + 1, x0] * (1 - fx) * fy + gray[y0 + 1, x0 + 1] * fx * fy)


def refine_corners(gray, corners, samples=24):
    """Corners from straight lines fitted to the outer edge of the black square (like the apriltag library).

    For each side, points along it are moved along the outward normal to the strongest dark->bright step
    (sub-sample by a parabola), a line is fitted to them, and adjacent lines are intersected. The search
    range stays inside the one-cell black border. Returns the input corners if a side cannot be fitted.
    한글: 검은 사각형 바깥 경계를 변마다 직선으로 맞추고 인접 직선의 교점을 모서리로 쓴다. cornerSubPix는 안쪽 칸에
    끌려 모서리가 약 0.4 px 안쪽으로 들어갔다(합성 시험, 1 m에서 각도 4~7°).
    """
    g = gray.astype(np.float32)
    c = np.asarray(corners, np.float64)
    centre = c.mean(axis=0)
    side = min(np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4))
    r = max(1.0, min(4.0, 0.4 * side / 8.0))  # stay inside the one-cell border / 테두리 한 칸 안
    offs = np.arange(-r, r + 1e-9, 0.25)
    lines = []
    for k in range(4):
        a, b = c[k], c[(k + 1) % 4]
        u = (b - a) / np.linalg.norm(b - a)
        n = np.array([u[1], -u[0]])
        if np.dot((a + b) / 2 - centre, n) < 0:
            n = -n  # outward / 바깥쪽
        pts = []
        for f in np.linspace(0.12, 0.88, samples):
            p = a + f * (b - a)
            prof = _bilinear(g, p[0] + offs * n[0], p[1] + offs * n[1])
            d = np.diff(prof)
            # Centroid of the positive gradient: argmax was biased where the step spans several equal samples.
            # 한글: 양의 기울기 무게중심(argmax는 같은 값이 이어지는 경사에서 앞쪽으로 치우쳤다).
            d = np.where(d > 0, d, 0.0)
            if d.sum() <= 20.0:
                continue
            t = float(np.sum(d * (offs[:-1] + 0.125)) / d.sum())
            pts.append(p + t * n)
        if len(pts) < samples // 2:
            return c
        pts = np.array(pts)
        m = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - m)
        lines.append((m, vt[0]))
    out = []
    for k in range(4):
        (p1, d1), (p2, d2) = lines[(k - 1) % 4], lines[k]
        A = np.array([d1, -d2]).T
        if abs(np.linalg.det(A)) < 1e-6:
            return c
        s1, _ = np.linalg.solve(A, p2 - p1)
        out.append(p1 + s1 * d1)
    out = np.array(out)
    # Reject a fit that moved a corner far (bad edge samples). / 많이 움직이면 버림
    if np.max(np.linalg.norm(out - c, axis=1)) > 3.0:
        return c
    return out


def object_points(size):
    """Tag corners in the tag frame, in the aruco corner order (x right, y up, z out of the face)."""
    h = size / 2.0
    return np.array([[-h, h, 0.0], [h, h, 0.0], [h, -h, 0.0], [-h, -h, 0.0]])


FLIP = np.diag([1.0, -1.0, -1.0])


def tag_pose(corners, size, K, D):
    """(R 3x3, t 3) of the tag in the camera optical frame, or None. / 카메라 옵티컬 기준 태그 자세.

    Solved in a y-down / z-into-the-tag frame so that a tag facing the camera is near the identity rotation:
    with the y-up frame it is a half turn, where OpenCV 4.6 rvec <-> matrix conversion is unstable (a frontal
    tag came back 6 deg off and mirrored). R is then turned back with FLIP.
    한글: 정면 태그가 π 회전이 되면 OpenCV 4.6의 rvec 변환이 불안정해(정면에서 6° 어긋나고 뒤집힘) y 아래·z 안쪽 좌표로 풀고 되돌린다.
    """
    ok, rvec, tvec = cv2.solvePnP(object_points(size) @ FLIP, corners, K, D, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        return None
    R, _ = cv2.Rodrigues(rvec)
    return R @ FLIP, tvec.reshape(3)


def reprojection_error(corners, size, K, D, R, t):
    """Mean corner reprojection error in pixels. / 모서리 재투영 오차(px)."""
    rvec, _ = cv2.Rodrigues(R @ FLIP)
    proj, _ = cv2.projectPoints(object_points(size) @ FLIP, rvec, t.reshape(3, 1), K, D)
    return float(np.mean(np.linalg.norm(proj.reshape(4, 2) - corners, axis=1)))


def rot_to_quat(R):
    """(x, y, z, w) of a rotation matrix. / 회전 행렬 → 쿼터니언."""
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        w, x, y, z = (R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        w, x, y, z = (R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        w, x, y, z = (R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s
    return x, y, z, w


def parse_sizes(text):
    """'3:0.05,7:0.16' -> {3: 0.05, 7: 0.16}. / id별 태그 크기."""
    out = {}
    for part in (text or '').split(','):
        if part.strip():
            k, v = part.split(':')
            out[int(k)] = float(v)
    return out


def render_tag(tag_id, side_px=200, quiet_px=None, image=None, top_left=(0, 0)):
    """Draw a 36h11 tag (black square side_px wide) with a white quiet zone; for the unit tests and sim fixtures."""
    dictionary = cv2.aruco.getPredefinedDictionary(DICT)
    tag = cv2.aruco.drawMarker(dictionary, tag_id, side_px, borderBits=1)
    q = side_px // 8 if quiet_px is None else quiet_px
    if image is None:
        image = np.full((side_px + 2 * q, side_px + 2 * q), 255, np.uint8)
        top_left = (q, q)
    x0, y0 = top_left
    image[y0:y0 + side_px, x0:x0 + side_px] = tag
    return image


def main():
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from geometry_msgs.msg import TransformStamped
    from sensor_msgs.msg import CameraInfo, Image
    from tf2_ros import TransformBroadcaster
    from vision_msgs.msg import Detection3D, Detection3DArray, ObjectHypothesisWithPose

    class AprilTagNode(Node):
        def __init__(self):
            super().__init__('apriltag_detector')
            gp = self.declare_parameter
            self.size = float(gp('tag_size_m', 0.10).value)
            self.sizes = parse_sizes(gp('tag_sizes', '').value)
            self.period = 1.0 / max(0.1, float(gp('max_rate_hz', 15.0).value))
            self.min_side = float(gp('min_side_px', 12.0).value)
            self.max_reproj = float(gp('max_reproj_px', 2.0).value)
            self.prefix = gp('frame_prefix', 'tag_').value
            self.detector = make_detector()
            self.K = self.D = None
            self.latest = None
            self.last_t = 0.0
            self.count = 0
            self.br = TransformBroadcaster(self)
            self.pub = self.create_publisher(Detection3DArray, 'apriltag/detections', 10)
            self.create_subscription(CameraInfo, gp('camera_info_topic', '/depth_cam/color/camera_info').value,
                                     self.on_info, qos_profile_sensor_data)
            self.create_subscription(Image, gp('image_topic', '/depth_cam/color/image_raw').value,
                                     self.on_image, qos_profile_sensor_data)
            # 가장 최근 영상만 처리 / process only the newest frame
            self.create_timer(0.01, self.process)
            self.create_timer(10.0, self.report)
            self.get_logger().info(f'AprilTag 36h11, size {self.size} m, overrides {self.sizes}')

        def on_info(self, m):
            self.K = np.array(m.k, dtype=np.float64).reshape(3, 3)
            self.D = np.array(m.d, dtype=np.float64) if len(m.d) else np.zeros(5)

        def on_image(self, m):
            self.latest = m

        def process(self):
            m, now = self.latest, self.get_clock().now().nanoseconds * 1e-9
            if m is None or self.K is None or now - self.last_t < self.period:
                return
            self.latest, self.last_t = None, now
            img = np.frombuffer(m.data, np.uint8)
            if m.encoding in ('rgb8', 'bgr8'):
                img = img.reshape(m.height, m.step)[:, :m.width * 3].reshape(m.height, m.width, 3)
                gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY if m.encoding == 'rgb8' else cv2.COLOR_BGR2GRAY)
            elif m.encoding == 'mono8':
                gray = img.reshape(m.height, m.step)[:, :m.width]
            else:
                self.get_logger().warn(f'unsupported encoding {m.encoding}', throttle_duration_sec=10.0)
                return
            arr = Detection3DArray()
            arr.header = m.header
            for tid, corners in detect(gray, self.detector, self.min_side):
                size = self.sizes.get(tid, self.size)
                pose = tag_pose(corners, size, self.K, self.D)
                if pose is None:
                    continue
                R, t = pose
                err = reprojection_error(corners, size, self.K, self.D, R, t)
                if err > self.max_reproj:
                    continue
                qx, qy, qz, qw = rot_to_quat(R)
                tf = TransformStamped()
                tf.header = m.header
                tf.child_frame_id = f'{self.prefix}{tid}'
                tf.transform.translation.x, tf.transform.translation.y, tf.transform.translation.z = map(float, t)
                tf.transform.rotation.x, tf.transform.rotation.y = qx, qy
                tf.transform.rotation.z, tf.transform.rotation.w = qz, qw
                self.br.sendTransform(tf)
                d = Detection3D()
                d.header = m.header
                d.id = str(tid)
                h = ObjectHypothesisWithPose()
                h.hypothesis.class_id = str(tid)
                h.hypothesis.score = float(max(0.0, 1.0 - err / self.max_reproj))
                h.pose.pose.position.x, h.pose.pose.position.y, h.pose.pose.position.z = map(float, t)
                h.pose.pose.orientation.x, h.pose.pose.orientation.y = qx, qy
                h.pose.pose.orientation.z, h.pose.pose.orientation.w = qz, qw
                d.results.append(h)
                d.bbox.center = h.pose.pose
                d.bbox.size.x = d.bbox.size.y = size
                arr.detections.append(d)
                self.count += 1
            self.pub.publish(arr)

        def report(self):
            self.get_logger().info(f'tag poses in the last 10 s: {self.count}')
            self.count = 0

    rclpy.init()
    node = AprilTagNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
