#!/usr/bin/env python3
"""Build area reference YAML from manually verified SINGLE-tool V5 NPZ captures.
No camera or robot commands. Never learns references from cluttered runtime frames.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import yaml
from work_vision.area_overlap import AreaSettings, measure_area, validate_capture, clean_area_masks, residual_fragment_px


def build_reference(paths, cfg, classes, min_samples=20, padding=.05):
    if min_samples<3 or not 0<=padding<.25:
        raise ValueError('invalid sample count or padding')
    samples={c:[] for c in classes}; reference_k=None
    for path in paths:
        path=Path(path)
        meta=json.loads(path.with_suffix('.json').read_text())
        if meta.get('algorithm_version') not in ('V5-area-first','V5.2-area-first','V5.3-area-first','V5.4-area-first','V5.5-area-first','V6.0-area-first'):
            raise ValueError(f'{path.name}: V5 capture required')
        with np.load(path,allow_pickle=False) as data:
            masks,labels,conf=data['masks'],data['class_ids'],data['confidences']
            if len(masks)!=1 or len(labels)!=1 or len(conf)!=1:
                raise ValueError(f'{path.name}: exactly one manually verified isolated tool required')
            cls=str(labels[0]); K=np.asarray(data['K'],float).reshape(3,3)
            if cls not in samples: raise ValueError(f'{path.name}: unexpected class {cls}')
            current_k=[float(K[0,0]),float(K[1,1]),float(K[0,2]),float(K[1,2])]
            if reference_k is None: reference_k=current_k
            geometry_cfg=AreaSettings(**{**vars(cfg),'reference_k':reference_k})
            validate_capture(data['T_reference_cam'],K,float(meta['table_z_mm']),masks[0].shape,geometry_cfg)
            clean_cfg=AreaSettings(**{**vars(cfg),'reference_areas':{}})
            cleaned,_=clean_area_masks([SimpleNamespace(mask=masks[0],class_id=cls,confidence=float(conf[0]))],clean_cfg)
            rec=measure_area(cleaned[0],clean_cfg)
            if rec['reason']!='missing_reference': raise ValueError(f'{path.name}: {rec["reason"]}')
            residual=residual_fragment_px(cleaned[0].mask)
            if residual>=50:
                print(f'Excluded {path.name}: {cls}, residual disconnected area {residual}px')
                continue
            samples[cls].append(rec['area_px'])
    refs={}
    for cls,values in samples.items():
        if len(values)<min_samples: raise ValueError(f'{cls}: {len(values)}/{min_samples} samples')
        low,med,high=np.percentile(values,[5,50,95])
        refs[cls]=dict(median_px=float(med),low_px=max(1.,float(low*(1-padding))),
                       high_px=min(float(np.prod(cfg.image_size_wh)),float(high*(1+padding))),
                       samples=len(values))
    AreaSettings(**{**vars(cfg),'reference_areas':refs,'reference_k':reference_k})
    return refs,reference_k


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path); p.add_argument('--config',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path); p.add_argument('--min-samples',type=int,default=20)
    p.add_argument('--padding',type=float,default=.05)
    a=p.parse_args(); config=yaml.safe_load(a.config.read_text()); opts=config['table_overlap']; cfg=AreaSettings(**opts['settings'])
    if a.output.resolve()==a.config.resolve(): p.error('output must not overwrite source config')
    paths=sorted(a.input.rglob('*.npz'))
    if not paths: p.error('no NPZ captures found')
    try: refs,k=build_reference(paths,cfg,list(config['tools']),a.min_samples,a.padding)
    except (ValueError,KeyError,OSError) as e: p.error(str(e))
    opts['settings']['reference_areas']=refs; opts['settings']['reference_k']=k
    a.output.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation: no silent overwrite of an existing reference.
    with a.output.open('x') as f: yaml.safe_dump({'table_overlap':opts},f,sort_keys=False,allow_unicode=True)
    print(yaml.safe_dump({'table_overlap':opts},sort_keys=False,allow_unicode=True))
    print(f'Saved {a.output}; replace only table_overlap block in cameras.yaml after review.')

if __name__=='__main__': main()
