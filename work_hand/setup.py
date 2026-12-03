from setuptools import setup

setup(
    name='work_hand',
    version='0.1.0',
    packages=['work_hand'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/work_hand']),
        ('share/work_hand', ['package.xml']),
    ],
    install_requires=['setuptools'],
    maintainer='B1',
    maintainer_email='team@example.com',
    description='Top-view palm detection and robot-base XY estimation',
    license='Apache-2.0',
    entry_points={'console_scripts': ['work_hand = work_hand.hand_node:main']},
)
