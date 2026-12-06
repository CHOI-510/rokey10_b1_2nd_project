from types import SimpleNamespace

import cv2
import numpy as np
from std_msgs.msg import Header

from work_vision.preview import draw_preview
from work_vision.vision_node import VisionNode


def test_preview_keeps_the_model_input_and_highlights_selected_candidates():
    image = np.zeros((80, 120, 3), dtype=np.uint8)
    chosen_mask = np.zeros(image.shape[:2], dtype=bool)
    other_mask = chosen_mask.copy()
    chosen_mask[40:60, 10:30] = True
    other_mask[40:60, 60:80] = True
    chosen = SimpleNamespace(mask=chosen_mask, class_id='hammer', confidence=0.9)
    other = SimpleNamespace(mask=other_mask, class_id='cutter', confidence=0.8)

    preview = draw_preview(image, [chosen, other], {id(chosen)}, 'TOOL SCAN')

    assert not image.any()
    chosen_color, other_color = preview[50, 20], preview[50, 70]
    assert chosen_color[1] > chosen_color[2]
    assert other_color[2] > other_color[1]


def test_vision_preview_publishes_a_jpeg_with_the_original_capture_stamp():
    sent = []
    vision = SimpleNamespace(preview_publishers={'robot_view': SimpleNamespace(publish=sent.append)})
    header = Header(frame_id='robot_view')
    header.stamp.sec = 123
    frame = SimpleNamespace(color=np.zeros((80, 120, 3), dtype=np.uint8), header=header)

    VisionNode.publish_preview(vision, 'robot_view', frame, [], set(), 'TOOL REFINE', 'J001')

    assert len(sent) == 1 and sent[0].header == header
    assert sent[0].format == 'jpeg'
    result = cv2.imdecode(np.frombuffer(bytes(sent[0].data), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert result.shape == frame.color.shape


def test_preview_draws_grasp_axis_and_hang_landmarks():
    image = np.zeros((90, 150, 3), dtype=np.uint8)
    preview = draw_preview(image, [], set(), 'VISION', marks=[
        ((40, 55), 'grasp', (1, 0), True),
        ((90, 65), 'ring center', None, False),
        ((130, 75), 'hook tip', None, False),
    ])
    assert not image.any()
    for x, y in ((40, 55), (55, 55), (90, 65), (130, 75)):
        assert tuple(preview[y, x]) == (255, 225, 75)
