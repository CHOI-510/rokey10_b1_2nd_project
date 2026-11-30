from setuptools import setup

package_name = 'work_fake'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_fake'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='Fake 공급자: 비전 서비스 + 로봇 Action 을 하나의 가상 세계로 구현',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'fake_world = work_fake.fake_world:main'
        ],
    },
)
