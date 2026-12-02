from glob import glob

from setuptools import setup

package_name = 'work_hands'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_hands'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='사진에서 작업자 손 찾기 (OpenCV + GPT-4o 확인). 실험 기능',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'hands_node = work_hands.hands_node:main',
            'try_hand = work_hands.try_hand:main',
        ],
    },
)
