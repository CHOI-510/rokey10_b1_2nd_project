"""Run ToolMate with the shared laptop defaults."""
from pathlib import Path
import runpy

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction, SetEnvironmentVariable


RL_ARGS = {
    'rl_samples': ('WORK_RL_SAMPLES', '2', ('1', '2')),
    'rl_hang': ('WORK_RL_HANG', 'direct', ('none', 'direct', 'qtable')),
    'rl_handoff': ('WORK_RL_HANDOFF', 'direct', ('none', 'direct', 'ppo')),
}


def generate_launch_description():
    system = runpy.run_path(str(Path(__file__).with_name('system.launch.py')))
    home = Path.home()
    models = home / 'ws_work/src/work_project/work_models'
    defaults = {
        'mode': 'real',
        'camera_mode': 'real',
        'tool_model': str(models / 'tool_best.pt'),
        'hang_model': str(models / 'hang_best.pt'),
        'assembly_judge_python': str(home / '.local/bin/toolmate-assembly-python'),
        'assembly_judge_model': str(models / 'smolvlm2_v2'),
        'handoff': 'true',
        'handoff_hand': 'true',
        'handoff_python': str(home / '.venvs/toolmate-hand/bin/python'),
        'handoff_model': str(home / 'models/hand_landmarker.task'),
    }

    def setup(context):
        given = dict(context.launch_configurations)
        environment = [
            SetEnvironmentVariable(variable, given.pop(name))
            for name, (variable, _, _) in RL_ARGS.items()
        ]
        return [*environment, *system['system_actions'](given)]

    return LaunchDescription([
        *system['declare_system_arguments'](defaults),
        *[DeclareLaunchArgument(name, default_value=default, choices=choices)
          for name, (_, default, choices) in RL_ARGS.items()],
        OpaqueFunction(function=setup),
    ])
