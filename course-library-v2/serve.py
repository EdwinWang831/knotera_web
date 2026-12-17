"""Local-only course reader and persistent classroom harness."""
import argparse
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    # Keep the existing python3 serve.py entrypoint usable with isolated dependencies.
    local_python = Path(__file__).parent / '.venv' / 'bin' / 'python'
    if Path(sys.prefix).resolve() != (Path(__file__).parent / '.venv').resolve() and local_python.exists():
        os.execv(str(local_python), [str(local_python), __file__, *sys.argv[1:]])
    import uvicorn
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8766)
    args=parser.parse_args()
    print(f'Preview: http://127.0.0.1:{args.port}/course-library-v2/',flush=True)
    uvicorn.run('classroom.api:app',host="0.0.0.0",port=args.port,log_level='warning',access_log=False)
