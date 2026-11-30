from setuptools import setup

package_name = 'work_common'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_common'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='공통 이름·Enum·에러코드·QoS·config 로더·좌표 변환',
    license='Apache-2.0',
    tests_require=['pytest'],
)
