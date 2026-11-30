from setuptools import setup

package_name = 'work_control'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_control', 'work_control.tasks'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='관제: JobCommand, 스케줄러, world, tasks',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'control_node = work_control.control_node:main',
            'cli = work_control.cli:main',
            'admin_gui = work_control.admin_gui:main'
        ],
    },
)
