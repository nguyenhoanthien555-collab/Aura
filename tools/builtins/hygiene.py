"""Reviewed Windows file organization: exclusive renames, durable undo, no deletion."""
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import threading
import uuid
from tools.base import Tool,ToolResult,ToolRisk,Parameter
from tools.outcome import SideEffect
from tools.builtins.filesystem import _contained,_resolve_roots

_LOCK=threading.RLock()
_GROUPS={
    'Images':{'.png','.jpg','.jpeg','.gif','.webp','.svg','.heic'},
    'Documents':{'.pdf','.docx','.xlsx','.pptx','.txt','.md','.csv'},
    'Archives':{'.zip','.7z','.rar','.tar','.gz'},
    'Code':{'.py','.js','.ts','.tsx','.jsx','.kt','.java','.html','.css'},
}


def _group(name):
    return next((group for group,extensions in _GROUPS.items() if Path(name).suffix.lower() in extensions),None)


def _hash(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size>20*1024*1024:raise ValueError('File is missing, linked or too large')
    digest=hashlib.sha256();size=0
    with path.open('rb') as stream:
        while chunk:=stream.read(65536):
            size+=len(chunk)
            if size>20*1024*1024:raise ValueError('File exceeded organization size limit')
            digest.update(chunk)
    return digest.hexdigest(),size


def _root(path,roots):
    root=_contained(str(Path(path).resolve()),roots)
    if not root.is_dir():raise ValueError('Select an existing permitted directory')
    return root


def _path(root,name,roots):
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or any(ord(c)<32 for c in name):raise ValueError('Invalid file name')
    parts=PurePosixPath(name).parts
    if name.startswith('/') or any(part.startswith('.') for part in parts):raise ValueError('Unsafe organization path')
    result=_contained(str(root.joinpath(*parts)),roots)
    if not result.is_relative_to(root):raise ValueError('Organization path escapes selected directory')
    return result


def _records(raw,root,roots):
    if not isinstance(raw,str) or len(raw)>60000:raise ValueError('Organization plan exceeds limit')
    data=json.loads(raw)
    if not isinstance(data,dict) or set(data)!={'version','root','files'} or data['version']!=1 or data['root']!=str(root):raise ValueError('Invalid organization plan')
    if not isinstance(data['files'],list) or len(data['files'])>100:raise ValueError('Too many planned files')
    seen=set();total=0
    for row in data['files']:
        if not isinstance(row,dict) or set(row)!={'source','destination','sha256','size'}:raise ValueError('Invalid planned file')
        source=row['source'];group=_group(source)
        if '/' in source or not group or row['destination']!=group+'/'+source:raise ValueError('Destination does not match file classification')
        for name in (source,row['destination']):
            _path(root,name,roots)
            if name.casefold() in seen:raise ValueError('Duplicate organization path')
            seen.add(name.casefold())
        if not isinstance(row['sha256'],str) or len(row['sha256'])!=64 or any(c not in '0123456789abcdef' for c in row['sha256']):raise ValueError('Invalid source fingerprint')
        if type(row['size']) is not int or not 0<=row['size']<=20*1024*1024:raise ValueError('Invalid file size')
        total+=row['size']
    if total>100*1024*1024:raise ValueError('Organization exceeds total byte budget')
    return data


class PlanFileOrganizationTool(Tool):
    name='desktop.plan_file_organization'
    description='Preview classification of up to 100 top-level files in an allowed directory; does not move files.'
    capability='filesystem.read';risk=ToolRisk.SENSITIVE;side_effect=SideEffect.READ_ONLY
    parameters=(Parameter(name='directory',description='Explicit permitted directory'),)
    def __init__(self,roots):self.roots=_resolve_roots(roots);super().__init__()
    def execute(self,directory):
        root=_root(directory,self.roots);files=[];total=0;truncated=False
        with os.scandir(root) as entries:
            for index,entry in enumerate(entries):
                if index>=200:truncated=True;break
                if entry.name.startswith('.') or not _group(entry.name) or entry.is_symlink() or not entry.is_file(follow_symlinks=False):continue
                target=_path(root,entry.name,self.roots)
                try:digest,size=_hash(target)
                except ValueError:continue
                if len(files)>=100 or total+size>100*1024*1024:truncated=True;break
                files.append({'source':entry.name,'destination':_group(entry.name)+'/'+entry.name,'sha256':digest,'size':size});total+=size
        plan={'version':1,'root':str(root),'files':files}
        return ToolResult(ok=True,tool=self.name,output=f'Prepared {len(files)} file moves; no file has moved.',
            data={'files':files,'plan_json':json.dumps(plan),'truncated':truncated,'moved':False})


class ApplyFileOrganizationTool(Tool):
    name='desktop.apply_file_organization'
    description='After reviewing an exact file plan, move files without overwrite and retain a durable undo manifest. Windows only.'
    capability='filesystem.write';risk=ToolRisk.DANGEROUS;side_effect=SideEffect.NON_IDEMPOTENT
    typed_confirmation_required=True
    confirm_each_call=True
    parameters=(Parameter(name='directory',description='Same explicit permitted directory'),Parameter(name='plan_json',description='Exact reviewed plan'))
    def __init__(self,roots):self.roots=_resolve_roots(roots);super().__init__()
    def execute(self,directory,plan_json):
        if os.name!='nt':raise ValueError('Exclusive Windows rename backend is unavailable')
        with _LOCK:
            root=_root(directory,self.roots);data=_records(plan_json,root,self.roots)
            return self._move(root,data)

    def _move(self,root,data,restore=False,manifest=None):
        pending=[]
        for row in data['files']:
            source=_path(root,row['destination'] if restore else row['source'],self.roots)
            target=_path(root,row['source'] if restore else row['destination'],self.roots)
            expected=(row['sha256'],row['size'])
            if not source.exists() and target.exists() and _hash(target)==expected:continue
            if target.exists() or _hash(source)!=expected:raise ValueError('File changed or destination already exists; prepare a fresh plan')
            pending.append((row,source,target))
        if not pending:return ToolResult(ok=True,tool=self.name,output='Exact plan already applied.',data={'already_applied':True,'manifest':manifest})
        if manifest is None:
            directory=_contained(str(root/'.aura-hygiene'),self.roots)
            if not directory.is_relative_to(root):raise ValueError('Undo directory escapes selected root')
            directory.mkdir(exist_ok=True)
            history=directory/(uuid.uuid4().hex+'.json')
            with history.open('x',encoding='utf-8') as stream:
                json.dump(data,stream);stream.flush();os.fsync(stream.fileno())
            manifest=str(history.relative_to(root)).replace('\\','/')
        moved=[]
        try:
            for row,source,target in pending:
                source=_path(root,str(source.relative_to(root)).replace('\\','/'),self.roots)
                target=_path(root,str(target.relative_to(root)).replace('\\','/'),self.roots)
                target.parent.mkdir(parents=True,exist_ok=True)
                if target.exists() or _hash(source)!=(row['sha256'],row['size']):raise ValueError('Source changed during organization')
                os.rename(source,target)  # Windows refuses an existing destination.
                moved.append(row['source'])
                if _hash(target)!=(row['sha256'],row['size']):raise ValueError('Concurrent edit detected; bytes preserved at destination')
        except Exception:
            return ToolResult(ok=False,status='UNKNOWN',tool=self.name,error='Organization interrupted; inspect undo manifest before continuing.',
                data={'manifest':manifest,'moved':moved,'restoring':restore})
        return ToolResult(ok=True,tool=self.name,output=f'{len(moved)} files '+('restored.' if restore else 'organized; undo manifest retained.'),
            data={'manifest':manifest,'moved':moved,'restoring':restore})


class RestoreFileOrganizationTool(ApplyFileOrganizationTool):
    name='desktop.restore_file_organization'
    description='Restore exact original file names from a reviewed undo manifest; refuse changed files or collisions. Windows only.'
    parameters=(Parameter(name='directory',description='Original permitted directory'),Parameter(name='manifest',description='Relative .aura-hygiene undo manifest'))
    def execute(self,directory,manifest):
        if os.name!='nt':raise ValueError('Exclusive Windows rename backend is unavailable')
        with _LOCK:
            root=_root(directory,self.roots)
            parts=PurePosixPath(manifest).parts
            if len(parts)!=2 or parts[0]!='.aura-hygiene' or len(parts[1])!=37 or not parts[1].endswith('.json') or any(c not in '0123456789abcdef' for c in parts[1][:-5]):raise ValueError('Invalid undo manifest')
            path=_contained(str(root.joinpath(*parts)),self.roots)
            if not path.is_relative_to(root) or path.stat().st_size>60000:raise ValueError('Invalid undo scope')
            data=_records(path.read_text(encoding='utf-8'),root,self.roots)
            return self._move(root,data,restore=True,manifest=manifest)
