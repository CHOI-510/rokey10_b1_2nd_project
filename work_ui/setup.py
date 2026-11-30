from setuptools import setup

package_name = 'work_ui'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_ui'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='사용자 UI (UI/DB 담당): /work/control_status 구독 + JobCommand 호출만',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'status_view = work_ui.status_view:main'
        ],
    },
)
