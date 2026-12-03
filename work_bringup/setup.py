import os
from glob import glob
from setuptools import setup

package_name = 'work_bringup'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_bringup'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
        (os.path.join('share', package_name, 'config', 'calib'), glob('config/calib/*.yaml')),
        (os.path.join('share', package_name, 'config', 'moveit'), glob('config/moveit/*')),
        (os.path.join('share', package_name, 'udev'), glob('udev/*')),
        (os.path.join('share', package_name, 'urdf'), glob('urdf/*.xacro')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='launch, config yaml, udev 규칙',
    license='Apache-2.0',
    tests_require=['pytest'],
)
