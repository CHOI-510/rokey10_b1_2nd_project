"""Compatibility entrypoint: generate all README SVG diagrams without raster fonts."""
from pathlib import Path
import runpy

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().with_name('generate_diagrams.py')), run_name='__main__')
