from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse

root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description='Package shared source, docs and project materials without local runtime data')
parser.add_argument('--github',action='store_true',help='Use the GitHub handoff folder and archive name')
args=parser.parse_args()
folder='Group24_Smart_Pantry_GitHub' if args.github else 'smart-pantry'
target=root.parent/'output'/('Group24_Smart_Pantry_GitHub.zip' if args.github else 'Group24_Smart_Pantry_Code.zip')
target.parent.mkdir(parents=True,exist_ok=True)
skip={'data','__pycache__','.git','.pytest_cache','.venv','venv','dist','output','tmp'}
private={'.env','config.json','calibration.json','ca.der','state.json.0','state.json.1','.DS_Store','Thumbs.db'}
with ZipFile(target,'w',ZIP_DEFLATED) as archive:
    for path in sorted(root.rglob('*')):
        rel=path.relative_to(root)
        shared_data=rel.as_posix()=='data/README.md'
        excluded=any(part in skip for part in rel.parts) and not shared_data
        local_env=path.name.startswith('.env') and path.name!='.env.example'
        if path.is_file() and not path.is_symlink() and not excluded and not local_env and path.name not in private and path.suffix not in ('.pyc','.log','.zip'):
            archive.write(path,Path(folder)/rel)
print(target)
