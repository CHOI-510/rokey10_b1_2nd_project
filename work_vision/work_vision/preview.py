"""Annotated snapshots from the same frames used by the vision services."""
import cv2
import numpy as np


def draw_preview(bgr, detections, selected, title, regions=(), marks=()):
    canvas = bgr.copy()
    for detection in detections:
        mask = detection.mask
        color = (110, 210, 85) if id(detection) in selected else (75, 175, 245)
        canvas[mask] = (canvas[mask].astype(np.uint16) + color) // 2
        mask_u8 = mask.astype(np.uint8)
        contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(canvas, contours, -1, color, 1)
        x, y, _, _ = cv2.boundingRect(mask_u8)
        cv2.putText(canvas, f'{detection.class_id} {detection.confidence:.0%}', (x, max(y - 4, 34)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    for rect, label in regions:
        x0, y0, x1, y1 = rect
        cv2.rectangle(canvas, (x0, y0), (x1, y1), (245, 200, 75), 1)
        cv2.putText(canvas, label, (x0, max(y0 - 4, 34)), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    (245, 200, 75), 1, cv2.LINE_AA)
    for pixel, label, axis, heading_known in marks:
        point = np.asarray(pixel, dtype=float)
        if point.shape != (2,) or not np.isfinite(point).all():
            continue
        center = tuple(np.rint(point).astype(int))
        color = (255, 225, 75)
        if axis is not None:
            direction = np.asarray(axis, dtype=float)
            if direction.shape == (2,) and np.isfinite(direction).all():
                start = tuple(np.rint(point - 24 * direction).astype(int))
                end = tuple(np.rint(point + 24 * direction).astype(int))
                if heading_known:
                    cv2.arrowedLine(canvas, start, end, color, 2, tipLength=0.25)
                else:
                    cv2.line(canvas, start, end, color, 2)
        cv2.drawMarker(canvas, center, color, cv2.MARKER_CROSS, 14, 2)
        cv2.putText(canvas, label, (center[0] + 7, max(34, center[1] - 7)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    canvas[:23] = (24, 24, 24)
    cv2.putText(canvas, title, (7, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.48,
                (250, 250, 250), 1, cv2.LINE_AA)
    return canvas
