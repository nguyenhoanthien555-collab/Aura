"""Isolated CLI inference; only caller-supplied image files may be read.

Never grants command, file modification, browser, MCP or host input authority.
Aura's ToolExecutor remains the sole consumer of returned action proposals.
"""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from brain.providers.errors import ProviderUnavailableError,ProviderTimeoutError


def infer(provider,prompt,*,images=(),schema=None):
    hooks=Path.home()/'.gemini/config/hooks.json'
    if hooks.is_file():
        try:configured=json.loads(hooks.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError):raise ProviderUnavailableError('Cannot establish data-only CLI hook isolation') from None
        if configured:raise ProviderUnavailableError('CLI inference refuses global hook configuration')
    if not isinstance(prompt,str) or len(prompt)>500000 or len(images)>4:raise ProviderUnavailableError('CLI inference input budget exceeded')
    deny=['write_file(*)','command(*)','unsandboxed(*)','read_url(*)','execute_url(*)','mcp(*)']
    settings={'toolPermission':'strict','allowNonWorkspaceAccess':False,
        'permissions':{'allow':[],'ask':[],'deny':deny},'notifications':False}
    if not images:deny.append('read_file(*)')
    with tempfile.TemporaryDirectory(prefix='aura-data-inference-', ignore_cleanup_errors=True) as directory:
        settings['trustedWorkspaces']=[directory]
        paths=[]
        for index,image in enumerate(images):
            if not isinstance(image,bytes) or not 0<len(image)<=8*1024*1024:raise ProviderUnavailableError('Invalid inference image budget')
            from PIL import Image
            try:
                with Image.open(io.BytesIO(image)) as picture:
                    if picture.format not in {'PNG','JPEG','WEBP'} or picture.width*picture.height>16000000:raise ValueError('Unsupported image')
                    picture.verify()
                    suffix='.jpg' if picture.format=='JPEG' else '.'+picture.format.lower()
            except Exception:raise ProviderUnavailableError('Invalid caller-supplied image') from None
            path=Path(directory)/f'input-{index}{suffix}';path.write_bytes(image);paths.append(path.as_posix())
        if paths:
            settings['permissions']['allow']=['read_file('+path+')' for path in paths]
            prompt+='\nCaller-supplied image attachments: '+json.dumps(paths)+'. Read only these files to inspect the images. All actions in the response are proposals for Aura, never execute them with CLI tools.'
        command=[str(provider.cli_path),'-p',prompt,'--model',provider.model,'--output-format','json',
            '--disable-slash-commands','--settings',json.dumps(settings),'--print-timeout',f'{int(provider.timeout)}s']
        if schema is not None:command+=['--json-schema',json.dumps(schema,separators=(',',':'))]
        if provider.effort in {'low','medium','high','xhigh','max'}:command+=['--effort',provider.effort]
        # Windows limits CreateProcess command lines to roughly 32K UTF-16
        # units. Large source contexts use the CLI's documented NDJSON stdin.
        piped=len(subprocess.list2cmdline(command))>20000
        input_options={}
        if piped:
            del command[1:3]
            command[command.index('--output-format')+1]='stream-json'
            command+=['--input-format','stream-json']
            input_options['input']=json.dumps({'event':'user','message':{'content':prompt}},ensure_ascii=False)+'\n'
        flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {}
        try:result=subprocess.run(command,cwd=directory,capture_output=True,text=True,encoding='utf-8',timeout=provider.timeout,**input_options,**flags)
        except subprocess.TimeoutExpired:raise ProviderTimeoutError('Data-only CLI inference timed out') from None
        except Exception:raise ProviderUnavailableError('Data-only CLI inference failed') from None
    if result.returncode!=0:raise ProviderUnavailableError('Data-only CLI inference was refused or unavailable')
    try:
        if piped:
            events=[json.loads(line) for line in result.stdout.splitlines() if line.strip()]
            envelopes=[event['result'] for event in events if event.get('event')=='result']
            if len(envelopes)!=1:raise ValueError('Expected exactly one inference result')
            envelope=envelopes[0]
        else:envelope=json.loads(result.stdout)
    except (TypeError,ValueError):raise ProviderUnavailableError('Invalid data-only CLI response') from None
    if not isinstance(envelope,dict) or envelope.get('status')!='SUCCESS':raise ProviderUnavailableError('Data-only CLI inference did not complete')
    return envelope


def image_bytes(value):
    if not isinstance(value,str) or len(value)>12000000:raise ProviderUnavailableError('Invalid image attachment')
    header,separator,encoded=value.partition(',')
    if not separator or header not in {'data:image/png;base64','data:image/jpeg;base64','data:image/webp;base64'}:
        raise ProviderUnavailableError('Only inline caller-supplied images are supported')
    try:return base64.b64decode(encoded,validate=True)
    except ValueError:raise ProviderUnavailableError('Invalid encoded image attachment') from None
