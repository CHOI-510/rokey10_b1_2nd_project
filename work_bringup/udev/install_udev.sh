#!/usr/bin/env bash
set -e
sudo cp "$(dirname "$0")/99-cobot-cameras.rules" /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
ls -l /dev/top_view /dev/side_view || echo "KERNELS 값을 실제 포트에 맞게 수정하세요"
