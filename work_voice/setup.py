from setuptools import setup

package_name = 'work_voice'

setup(
    name=package_name,
    version='0.1.0',
    packages=['work_voice'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='B1',
    maintainer_email='team@example.com',
    description='음성: wakeword -> STT -> 명령 해석(키워드 우선, LLM) -> JobCommand, TTS',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'voice_node = work_voice.voice_node:main',
            'tts_node = work_voice.tts_node:main'
        ],
    },
)
