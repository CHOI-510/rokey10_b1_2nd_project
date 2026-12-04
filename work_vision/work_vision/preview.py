"""Annotated snapshots from the same frames used by the vision services."""
import cv2
import numpy as np


def draw_preview(bgr, detections, selected, title, regions=()):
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
    canvas[:23] = (24, 24, 24)
    cv2.putText(canvas, title, (7, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.48,
                (250, 250, 250), 1, cv2.LINE_AA)
    return canvas
