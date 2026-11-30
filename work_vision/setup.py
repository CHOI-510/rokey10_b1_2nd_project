from setuptools import setup

package_name = 'work_vision'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_vision'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='비전: InspectBoard / LocateTools / CaptureImage',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'vision_node = work_vision.vision_node:main',
            'udp_camera = work_vision.udp_camera:main'
        ],
    },
)
