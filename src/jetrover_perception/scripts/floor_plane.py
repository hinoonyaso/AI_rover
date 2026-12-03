#!/usr/bin/env python3
# 한글: 바닥 평면 맞추기(ROS 없이 쓰는 공용 함수). 깊이 장애물 필터(sparse_point_cloud.py, troubleshooting/061)와
#       안전통로 판정(aisle_check.py)이 같이 쓴다.
"""Floor plane fit shared by the depth obstacle filter (troubleshooting/061) and the aisle check (no ROS)."""
import numpy as np


def fit_floor_plane(points, min_samples=30, inlier_m=0.01, min_inlier_fraction=0.5):
    """Least-squares plane z = a*x + b*y + c, refit once on the inliers (drops a low object's top).

    한글: 최소제곱 평면 z = ax + by + c. 한 번 맞춘 뒤 잔차 inlier_m 안의 점으로 다시 맞춘다(낮은 물체 윗면 제거).
    """
    if len(points) < min_samples:
        return None
    a = np.column_stack((points[:, 0], points[:, 1], np.ones(len(points))))
    coef = np.linalg.lstsq(a, points[:, 2], rcond=None)[0]
    keep = np.abs(a @ coef - points[:, 2]) <= inlier_m
    # Most candidates must lie on the plane, otherwise it is not the floor. / 대부분이 평면 위여야 바닥이다.
    if keep.sum() < max(min_samples, min_inlier_fraction * len(points)):
        return None
    return np.linalg.lstsq(a[keep], points[keep, 2], rcond=None)[0]
