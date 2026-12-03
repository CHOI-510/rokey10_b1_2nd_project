from glob import glob

from setuptools import setup

package_name = 'work_assembly'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_assembly'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
        ('share/' + package_name + '/references', glob('references/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='사진으로 조립 단계 완료 여부 판단 (GPT-4o)',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'assembly_stage_node = work_assembly.assembly_stage_node:main',
            'assembly_node = work_assembly.assembly_node:main',
            'try_judge = work_assembly.try_judge:main',
        ],
    },
)
