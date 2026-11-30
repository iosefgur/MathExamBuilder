"""python -m mathexam.web [--port 8080]"""

import argparse

import uvicorn

parser = argparse.ArgumentParser()
parser.add_argument("--host", default="0.0.0.0")  # inside the container; compose publishes on 127.0.0.1 only
parser.add_argument("--port", type=int, default=8080)
parser.add_argument("--reload", action="store_true")
args = parser.parse_args()
uvicorn.run("mathexam.web.app:app", host=args.host, port=args.port, reload=args.reload,
            reload_dirs=["/app/src/mathexam"] if args.reload else None, log_level="info")
