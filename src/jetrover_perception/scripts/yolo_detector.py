#!/usr/bin/env python3
"""YOLO11n (COCO) TensorRT FP16 detector -> vision_msgs/Detection2DArray on /detections.

PRD prd/yolo-detection.md (2026-12-16). The engine is built on the Jetson with trtexec from the host-exported ONNX
(tools/perception/yolo/). GPU buffers use libcudart through ctypes (no pycuda on the Jetson). Only the latest frame is
processed (queue 1); timing per stage is logged every `stats_period_s`.
한글: TensorRT FP16 YOLO11n 검출 노드. pycuda가 없어 libcudart를 ctypes로 쓴다. 최신 프레임만 처리하고,
단계별 지연(전처리·추론·후처리)을 주기적으로 로그에 남긴다. 순수 함수는 ROS·GPU 없이 단위시험한다.
"""
import ctypes
import time

import numpy as np

COCO_NAMES = (
    'person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat', 'traffic light',
    'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse', 'sheep', 'cow',
    'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag', 'tie', 'suitcase', 'frisbee',
    'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove', 'skateboard', 'surfboard',
    'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple',
    'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch',
    'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone',
    'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase', 'scissors', 'teddy bear',
    'hair drier', 'toothbrush')


# ---------- pure helpers (unit-tested without ROS/GPU) / 순수 함수 ----------

def letterbox_params(h, w, size=640):
    """Scale and (top, left) padding that fit an h x w image into size x size keeping the aspect ratio."""
    r = min(size / h, size / w)
    nh, nw = round(h * r), round(w * r)
    return r, (size - nh) // 2, (size - nw) // 2, nh, nw


def preprocess(img_rgb, size=640):
    """RGB uint8 HxWx3 -> float32 1x3xSxS in [0, 1], grey (114) padding, plus (r, top, left)."""
    import cv2
    h, w = img_rgb.shape[:2]
    r, top, left, nh, nw = letterbox_params(h, w, size)
    canvas = np.full((size, size, 3), 114, np.uint8)
    canvas[top:top + nh, left:left + nw] = cv2.resize(img_rgb, (nw, nh), interpolation=cv2.INTER_LINEAR)
    x = canvas.transpose(2, 0, 1)[None].astype(np.float32) * (1.0 / 255.0)
    return np.ascontiguousarray(x), (r, top, left)


def nms(boxes, scores, iou_thr):
    """Greedy NMS on xyxy boxes; returns kept indices, highest score first."""
    order = np.argsort(-scores)
    keep = []
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i = order[0]
        keep.append(int(i))
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / np.maximum(area[i] + area[rest] - inter, 1e-9)
        order = rest[iou <= iou_thr]
    return keep


def postprocess(out, conf_thr, iou_thr, letterbox, img_hw, max_det=100):
    """Raw YOLO output (84 x N or 1 x 84 x N) -> (xyxy in image pixels, score, class id) arrays.

    Rows 0-3 are cx, cy, w, h in the network input; rows 4.. class scores (no objectness in YOLO11).
    NMS per class (boxes offset by class id). 한글: 클래스별 NMS 후 원영상 좌표로 되돌린다.
    """
    out = np.asarray(out, np.float32).reshape(out.shape[-2], out.shape[-1])
    scores_all = out[4:]
    cls = scores_all.argmax(0)
    conf = scores_all[cls, np.arange(out.shape[1])]
    m = conf > conf_thr
    if not m.any():
        return np.zeros((0, 4), np.float32), np.zeros(0, np.float32), np.zeros(0, np.int64)
    cx, cy, bw, bh = out[0, m], out[1, m], out[2, m], out[3, m]
    boxes = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], 1)
    conf, cls = conf[m], cls[m]
    offset = cls[:, None].astype(np.float32) * 4096.0
    keep = nms(boxes + offset, conf, iou_thr)[:max_det]
    boxes, conf, cls = boxes[keep], conf[keep], cls[keep]
    r, top, left = letterbox
    h, w = img_hw
    boxes = (boxes - np.array([left, top, left, top], np.float32)) / r
    boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, w)
    boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, h)
    return boxes, conf, cls


# ---------- TensorRT runner (ctypes libcudart) / TensorRT 실행 ----------

class TrtRunner:
    """One-input, one-output TensorRT engine with device buffers from libcudart via ctypes."""

    H2D, D2H = 1, 2

    def __init__(self, engine_path):
        import tensorrt as trt
        self.cudart = ctypes.CDLL('libcudart.so')
        self.logger = trt.Logger(trt.Logger.WARNING)
        with open(engine_path, 'rb') as f:
            self.engine = trt.Runtime(self.logger).deserialize_cuda_engine(f.read())
        if self.engine is None:
            raise RuntimeError(f'cannot deserialize {engine_path}')
        self.ctx = self.engine.create_execution_context()
        self.stream = ctypes.c_void_p()
        self._check(self.cudart.cudaStreamCreate(ctypes.byref(self.stream)), 'cudaStreamCreate')
        self.host, self.dev, self.inputs, self.outputs = {}, {}, [], []
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            shape = tuple(self.engine.get_tensor_shape(name))
            dtype = trt.nptype(self.engine.get_tensor_dtype(name))
            self.host[name] = np.zeros(shape, dtype)
            ptr = ctypes.c_void_p()
            self._check(self.cudart.cudaMalloc(ctypes.byref(ptr), ctypes.c_size_t(self.host[name].nbytes)),
                        'cudaMalloc')
            self.dev[name] = ptr
            self.ctx.set_tensor_address(name, ptr.value)
            (self.inputs if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT
             else self.outputs).append(name)
        if len(self.inputs) != 1 or len(self.outputs) != 1:
            raise RuntimeError(f'expected 1 input and 1 output, got {self.inputs} {self.outputs}')
        self.input_shape = self.host[self.inputs[0]].shape

    def _check(self, rc, what):
        if rc != 0:
            raise RuntimeError(f'{what} failed with CUDA error {rc}')

    def _copy(self, dst, src, nbytes, kind):
        self._check(self.cudart.cudaMemcpyAsync(dst, src, ctypes.c_size_t(nbytes), kind, self.stream),
                    'cudaMemcpyAsync')

    def infer(self, x):
        """x: float32 array of the input shape -> output array (copy)."""
        name_in, name_out = self.inputs[0], self.outputs[0]
        x = np.ascontiguousarray(x, self.host[name_in].dtype)
        self._copy(self.dev[name_in], x.ctypes.data_as(ctypes.c_void_p), x.nbytes, self.H2D)
        if not self.ctx.execute_async_v3(self.stream.value):
            raise RuntimeError('execute_async_v3 failed')
        out = self.host[name_out]
        self._copy(out.ctypes.data_as(ctypes.c_void_p), self.dev[name_out], out.nbytes, self.D2H)
        self._check(self.cudart.cudaStreamSynchronize(self.stream), 'cudaStreamSynchronize')
        return out.copy()

    def close(self):
        for ptr in self.dev.values():
            self.cudart.cudaFree(ptr)
        self.dev = {}
        if self.stream:
            self.cudart.cudaStreamDestroy(self.stream)
            self.stream = None


# ---------- ROS node / ROS 노드 ----------

def main():
    import rclpy
    from cv_bridge import CvBridge
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image
    from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

    class YoloDetector(Node):
        def __init__(self):
            super().__init__('yolo_detector')
            self.declare_parameter('engine_path', '')
            self.declare_parameter('image_topic', '/depth_cam/color/image_raw')
            self.declare_parameter('conf_threshold', 0.25)
            self.declare_parameter('iou_threshold', 0.45)
            self.declare_parameter('publish_annotated', False)
            self.declare_parameter('stats_period_s', 5.0)
            engine = self.get_parameter('engine_path').value
            if not engine:
                raise RuntimeError('engine_path parameter is required (build with tools/perception/yolo/)')
            self.trt = TrtRunner(engine)
            self.size = int(self.trt.input_shape[-1])
            self.conf = float(self.get_parameter('conf_threshold').value)
            self.iou = float(self.get_parameter('iou_threshold').value)
            self.bridge = CvBridge()
            self.pub = self.create_publisher(Detection2DArray, 'detections', 10)
            self.pub_img = (self.create_publisher(Image, 'detections/image', 1)
                            if self.get_parameter('publish_annotated').value else None)
            self.latest = None
            self.create_subscription(Image, self.get_parameter('image_topic').value, self.on_image,
                                     qos_profile_sensor_data)
            self.create_timer(0.002, self.process)
            self.times, self.frames_in, self.dropped = [], 0, 0
            self.period = float(self.get_parameter('stats_period_s').value)
            self.t_stats = time.monotonic()
            self.trt.infer(np.zeros(self.trt.input_shape, np.float32))   # warm-up / 예열
            self.get_logger().info(f'engine {engine} input {self.trt.input_shape} ready')

        def on_image(self, msg):
            self.frames_in += 1
            if self.latest is not None:
                self.dropped += 1   # replaced before processing / 처리 전에 새 프레임으로 교체
            self.latest = msg

        def process(self):
            msg, self.latest = self.latest, None
            if msg is None:
                return
            t0 = time.perf_counter()
            img = self.bridge.imgmsg_to_cv2(msg, 'rgb8')
            x, lb = preprocess(img, self.size)
            t1 = time.perf_counter()
            out = self.trt.infer(x)
            t2 = time.perf_counter()
            boxes, conf, cls = postprocess(out, self.conf, self.iou, lb, img.shape[:2])
            arr = Detection2DArray(header=msg.header)
            for (x1, y1, x2, y2), s, c in zip(boxes, conf, cls):
                d = Detection2D(header=msg.header)
                d.bbox.center.position.x = float((x1 + x2) / 2)
                d.bbox.center.position.y = float((y1 + y2) / 2)
                d.bbox.size_x = float(x2 - x1)
                d.bbox.size_y = float(y2 - y1)
                h = ObjectHypothesisWithPose()
                h.hypothesis.class_id = COCO_NAMES[int(c)]
                h.hypothesis.score = float(s)
                d.results.append(h)
                arr.detections.append(d)
            self.pub.publish(arr)
            t3 = time.perf_counter()
            if self.pub_img is not None:
                self.publish_annotated(img, boxes, conf, cls, msg.header)
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
            age = self.get_clock().now().nanoseconds * 1e-9 - stamp
            self.times.append((t1 - t0, t2 - t1, t3 - t2, t3 - t0, age))
            self.report()

        def publish_annotated(self, img, boxes, conf, cls, header):
            import cv2
            vis = img.copy()
            for (x1, y1, x2, y2), s, c in zip(boxes.astype(int), conf, cls):
                cv2.rectangle(vis, (x1, y1), (x2, y2), (255, 0, 0), 2)
                cv2.putText(vis, f'{COCO_NAMES[int(c)]} {s:.2f}', (x1, max(12, y1 - 4)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 0, 0), 1)
            out = self.bridge.cv2_to_imgmsg(vis, 'rgb8')
            out.header = header
            self.pub_img.publish(out)

        def report(self):
            now = time.monotonic()
            dt = now - self.t_stats
            if dt < self.period or not self.times:
                return
            t = np.array(self.times) * 1000.0
            med, p99 = np.median(t, 0), np.percentile(t, 99, 0)
            self.get_logger().info(
                f'fps {len(t) / dt:.1f} (in {self.frames_in / dt:.1f}, dropped {self.dropped}) | ms median/p99 '
                f'pre {med[0]:.1f}/{p99[0]:.1f} infer {med[1]:.1f}/{p99[1]:.1f} post {med[2]:.1f}/{p99[2]:.1f} '
                f'total {med[3]:.1f}/{p99[3]:.1f} | image age at publish {med[4]:.1f}/{p99[4]:.1f}')
            self.times, self.frames_in, self.dropped, self.t_stats = [], 0, 0, now

    rclpy.init()
    node = YoloDetector()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.trt.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
