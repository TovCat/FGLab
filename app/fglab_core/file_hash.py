"""Checksums with bounded I/O memory, including multi-gigabyte fields."""
import hashlib
from pathlib import Path


def sha256_file(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while True:
            block=stream.read(1024*1024)
            if not block:break
            digest.update(block)
    return digest.hexdigest()
