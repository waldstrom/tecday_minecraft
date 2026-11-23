"""A worker already isolates browser jobs. Native builds can parallelize I/O."""
import sys
from contextlib import contextmanager


@contextmanager
def io_map(workers):
    if sys.platform == "emscripten":
        yield map
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            yield pool.map
