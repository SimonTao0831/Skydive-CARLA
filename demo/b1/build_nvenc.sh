#!/bin/sh
set -eu
cd "$(dirname "$0")"
flags=$(pkg-config --cflags --libs libavcodec libavutil)
# Build beside the source so the Python module can load it from any cwd.
cc -std=c11 -O2 -Wall -Wextra -fPIC -shared -Wl,-z,defs nv.c -o nv.so.tmp $flags
mv nv.so.tmp nv.so
sha256sum nv.so
