"""Official OCC release installation in per-user AppData, outside the app."""
from pathlib import Path,PurePosixPath
import hashlib,json,os,shutil,tarfile,tempfile,urllib.request
from ensure_runtime import data_root
from startup_progress import publish

VERSION='0.9.5'
RELEASE='https://api.github.com/repos/peterspackman/occ/releases/tags/v'+VERSION

def ensure_occ(log=print):
    publish(90,'Подготовка OCC')
    override=os.environ.get('FGLAB_OCC')
    if override and Path(override).is_file():publish(95,'OCC найден');return Path(override)
    root=data_root()/('occ-'+VERSION);binary=root/'bin'/('occ.exe' if os.name=='nt' else 'occ')
    if binary.is_file():publish(95,'OCC найден');return binary
    platform='windows-x86_64' if os.name=='nt' else 'linux-x86_64-static'
    name='occ-'+VERSION+'-'+platform+'.tar.xz';log('Загрузка официального OCC '+VERSION)
    request=urllib.request.Request(RELEASE,headers={'Accept':'application/vnd.github+json','User-Agent':'FGLab/0.7.0'})
    release=json.load(urllib.request.urlopen(request,timeout=60));asset=next((a for a in release['assets'] if a['name']==name),None)
    if not asset:raise RuntimeError('В официальном релизе OCC нет пакета '+name)
    url=asset['browser_download_url']
    if not url.startswith('https://github.com/peterspackman/occ/releases/download/v'+VERSION+'/'):raise RuntimeError('Неверный источник пакета OCC.')
    data_root().mkdir(parents=True,exist_ok=True);work=Path(tempfile.mkdtemp(prefix='occ-download-',dir=data_root()))
    try:
        archive=work/name;digest=hashlib.sha256()
        with urllib.request.urlopen(url,timeout=120) as source,archive.open('wb') as target:
            while True:
                block=source.read(1024*1024)
                if not block:break
                target.write(block);digest.update(block)
                publish(90+min(3,int(target.tell()/max(1,asset['size'])*4)),'Загрузка OCC')
                if target.tell()>100_000_000:raise RuntimeError('Слишком большой пакет OCC.')
        if archive.stat().st_size!=asset['size']:raise RuntimeError('Неполная загрузка OCC.')
        expected=asset.get('digest')
        if expected and expected!='sha256:'+digest.hexdigest():raise RuntimeError('Контрольная сумма OCC не совпала.')
        publish(94,'Распаковка OCC')
        unpack=work/'unpacked';unpack.mkdir()
        with tarfile.open(archive,'r:xz') as tar:
            if sum(m.size for m in tar.getmembers())>500_000_000:raise RuntimeError('Слишком большой распакованный пакет OCC.')
            for member in tar.getmembers():
                path=PurePosixPath(member.name)
                if path.is_absolute() or '..' in path.parts:raise RuntimeError('Небезопасный путь в пакете OCC.')
                dest=unpack.joinpath(*path.parts)
                if member.isdir():dest.mkdir(parents=True,exist_ok=True)
                elif member.isfile():
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with tar.extractfile(member) as source,dest.open('wb') as target:shutil.copyfileobj(source,target)
                    if member.mode&0o111:dest.chmod(0o755)
        candidates=list(unpack.rglob('occ.exe' if os.name=='nt' else 'occ'));candidates=[p for p in candidates if p.is_file() and p.parent.name=='bin']
        if len(candidates)!=1:raise RuntimeError('Не найдена однозначная структура пакета OCC.')
        package=candidates[0].parent.parent
        if root.exists():shutil.rmtree(root)
        shutil.move(str(package),str(root))
        (root/'download.json').write_text(json.dumps({'url':url,'sha256':digest.hexdigest(),'release_digest':expected},indent=2),encoding='utf8')
        if not binary.is_file():raise RuntimeError('OCC не установлен.')
        publish(95,'OCC установлен');return binary
    finally:shutil.rmtree(work,ignore_errors=True)
