from setuptools import setup

package_name = 'work_database'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_database'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools', 'pymongo>=4,<5', 'dnspython>=2,<3', 'python-dotenv>=1,<2'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='DB: 결과·로그 구독 저장 (관제는 DB를 기다리지 않음)',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'db_node = work_database.db_node:main'
        ],
    },
)
