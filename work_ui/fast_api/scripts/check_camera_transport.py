"""ROS 원본 수신량과 FastAPI 상태를 함께 기록한다. 설정은 변경하지 않는다."""
import argparse
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--prefix", default="/camera")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300:
        parser.error("--seconds는 1~300이어야 합니다")

    rclpy.init(args=[])
    node = rclpy.create_node("ui_camera_transport_check")
    stats = {}
    subscriptions = []
    start = time.monotonic()

    def status():
        try:
            with urllib.request.urlopen(args.api.rstrip("/") + "/api/cameras", timeout=2) as response:
                return json.load(response)
        except Exception as exc:
            return {"error": str(exc)}

    for view in ("top_view", "side_view", "robot_view"):
        topic = f"{args.prefix.rstrip('/')}/{view}/image_raw/compressed"
        stats[topic] = {"frames": 0, "bytes": 0, "last": None, "max_gap_s": 0.0}

        def receive(message, topic=topic):
            sample = stats[topic]
            now = time.monotonic()
            previous = sample["last"] if sample["last"] is not None else start
            sample["max_gap_s"] = max(sample["max_gap_s"], now - previous)
            sample["last"] = now
            sample["frames"] += 1
            sample["bytes"] += len(message.data)

        subscriptions.append(node.create_subscription(
            CompressedImage, topic, receive, qos_profile_sensor_data,
        ))

    try:
        # HTTP 대기가 ROS 콜백 처리를 막지 않도록 별도 스레드에서 조회한다.
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(status)
            next_poll = start
            while time.monotonic() - start < args.seconds:
                rclpy.spin_once(node, timeout_sec=0.05)
                now = time.monotonic()
                if pending is not None and pending.done():
                    print(json.dumps({"kind": "api", "elapsed_s": round(now - start, 2),
                                      "status": pending.result()}, ensure_ascii=False), flush=True)
                    pending = None
                    next_poll = now + 2
                if pending is None and now >= next_poll:
                    pending = pool.submit(status)
            end = time.monotonic()
            elapsed = end - start
            for topic, sample in stats.items():
                last = sample.pop("last")
                sample["max_gap_s"] = round(max(sample["max_gap_s"], end - (last if last is not None else start)), 2)
                sample["last_age_s"] = round(end - last, 2) if last is not None else None
                sample["received_hz"] = round(sample["frames"] / elapsed, 2)
                sample["received_mbps"] = round(sample["bytes"] * 8 / elapsed / 1_000_000, 3)
                sample["mean_jpeg_bytes"] = round(sample["bytes"] / max(1, sample["frames"]))
                sample["publishers"] = len(node.get_publishers_info_by_topic(topic))
            print(json.dumps({"kind": "ros_summary", "elapsed_s": round(elapsed, 2),
                              "topics": stats}, ensure_ascii=False), flush=True)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
