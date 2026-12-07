"""Build a clean ZIP matching this repository's root + project-subfolder layout."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def package(destination=None):
    project = Path(__file__).resolve().parents[1]
    repository = project.parent
    destination = Path(destination) if destination else repository/'output/SmartPantry_GitHub_Upload.zip'
    skip_dirs = {'.git', '.venv', 'venv', '__pycache__', '.pytest_cache', 'node_modules', 'output', 'dist', 'tmp'}
    private_names = {'config.json', 'calibration.json', 'usb_calibration.json', 'ca.der', '.DS_Store', 'Thumbs.db'}
    files = []
    for name in ('.gitignore', 'README.md', 'UPLOAD_GUIDE.md'):
        source = repository/name
        if not source.is_file() or source.is_symlink():
            raise FileNotFoundError('Repository metadata missing: '+str(source))
        files.append((source, name))
    for source in sorted(project.rglob('*')):
        rel = source.relative_to(project)
        if not source.is_file() or source.is_symlink() or any(p in skip_dirs for p in rel.parts):
            continue
        if rel.parts[0] == 'data' and rel.as_posix() != 'data/README.md':
            continue
        if source.name in private_names or source.name.startswith('state.json') or '.simstate' in source.name:
            continue
        if source.name.startswith('.env') and source.name != '.env.example':
            continue
        if source.suffix in ('.db', '.sqlite', '.sqlite3', '.pyc', '.log', '.zip') or any(source.name.endswith(x) for x in ('.db-wal','.db-shm','.db-journal')):
            continue
        files.append((source, project.name+'/'+rel.as_posix()))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, 'w', ZIP_DEFLATED) as archive:
        for source, name in files:
            archive.write(source, name)
    with ZipFile(destination) as archive:
        assert archive.testzip() is None
        for source, name in files:
            assert archive.read(name) == source.read_bytes(), name
    print(str(destination))
    print('%s verified files; runtime data and credentials excluded by path rules.' % len(files))
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    package(parser.parse_args().output)
