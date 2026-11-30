# STATUS: COMMON | 관제 | 조립 단계 ID
"""단계 ID 는 관제(recipe.yaml: 순서·안내·공구)와 work_assembly(criteria.yaml: 확인 기준)가 같이 쓴다."""


def step_ids(recipe):
    """[시작 확인 ID, 1단계 ID, ...]. 비었거나 겹치면 ValueError."""
    ids = [recipe['start']['id']] + [s['id'] for s in recipe['steps']]
    if not recipe['steps'] or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError(f'recipe.yaml 단계 ID 가 비었거나 겹침: {ids}')
    return ids
