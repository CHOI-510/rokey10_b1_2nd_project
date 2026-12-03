"""기존 실행 경로 호환. 실시간 경로는 ROS 노드가 아닌 FastAPI 영상을 읽는 손 검출 앱이다."""
from .runtime import main

__all__ = ['main']


if __name__ == '__main__':
    main()
