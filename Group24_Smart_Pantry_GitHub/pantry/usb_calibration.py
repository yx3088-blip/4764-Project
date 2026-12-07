"""Versioned, checksummed calibration profiles, written atomically on this computer."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import uuid
from datetime import datetime, timezone

HARDWARE = 'hx711-a128-b32-gpio18-17'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def load_profile(path):
    with Path(path).open(encoding='utf-8') as f:
        record = json.load(f)
    if not isinstance(record, dict):
        raise ValueError('Calibration must be an object')
    checksum = record.pop('checksum', None)
    if checksum != hashlib.sha256(canonical(record)).hexdigest():
        raise ValueError('Calibration checksum mismatch')
    if record.get('schema') != 1 or record.get('hardware') != HARDWARE:
        raise ValueError('Unsupported calibration profile')
    if not isinstance(record.get('revision'), str) or len(record['revision']) != 32:
        raise ValueError('Invalid calibration revision')
    values = [record.get('zero'), record.get('zero_b')]
    coefficients = record.get('coefficients')
    if not isinstance(coefficients, list) or len(coefficients) != 2:
        raise ValueError('Two calibration coefficients required')
    for value in values + coefficients:
        if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value):
            raise ValueError('Invalid calibration number')
    if any(not -8388608 < value < 8388607 for value in values):
        raise ValueError('Invalid calibration zero')
    if any(abs(value) <= 1e-12 for value in coefficients):
        raise ValueError('Invalid calibration coefficient')
    return record


def save_profile(path, zero, zero_b, coefficients):
    record = dict(schema=1, hardware=HARDWARE, revision=uuid.uuid4().hex,
                  saved_at=datetime.now(timezone.utc).isoformat(),
                  zero=zero, zero_b=zero_b, coefficients=list(coefficients))
    record['checksum'] = hashlib.sha256(canonical(record)).hexdigest()
    if path is not None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb', prefix=path.name+'.', suffix='.tmp',
                                             dir=path.parent, delete=False) as f:
                temporary = Path(f.name)
                f.write(canonical(record)+b'\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return record
