from setuptools import setup

package_name = 'work_robot'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_robot'],
    package_data={'work_robot': ['rl_models/*']},
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='로봇: MoveTo / PickPlace Action 서버 (로봇 독점)',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'robot_node = work_robot.robot_node:main'
        ],
    },
)
