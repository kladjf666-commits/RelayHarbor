"""Keep only deny rules in Verge's regenerated and cached configurations."""
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import control
import routing

GROUP = 'RH_Only_Deny'
START = '// RelayHarbor deny BEGIN\n'
END = '// RelayHarbor deny END\n'
MODE = '# RelayHarbor previous lookup: '


class Conflict(ValueError):
    pass


def paths(apps):
    return [routing.normalize(app['path']) for app in apps
            if app['policy']=='residential' and app.get('adapter')!='firefox']


def rules(targets):
    return ['SUB-RULE,(PROCESS-PATH,'+path+'),'+GROUP for path in targets]


def block(targets):
    return (START+
            '  config["find-process-mode"] = "always";\n'
            '  config["sub-rules"] = config["sub-rules"] || {};\n'
            '  config["sub-rules"]["'+GROUP+'"] = ["MATCH,REJECT"];\n'
            '  config.rules = '+json.dumps(rules(targets)) + '.concat(config.rules || []);\n'+END)


def script(text, targets):
    # Accept only a passthrough main. Never silently replace a custom script.
    if START in text or END in text:
        if text.count(START)!=1 or text.count(END)!=1:
            raise Conflict('Verge 全局脚本的保护段不完整，请检查 Script.js。')
        start=text.index(START)
        end=text.index(END)+len(END)
        part=text[start:end]
        try:
            raw=part.split('  config.rules = ',1)[1]
            stored=json.JSONDecoder().raw_decode(raw)[0]
            keys=[r[len('SUB-RULE,(PROCESS-PATH,'):-len('),'+GROUP)] for r in stored]
            if block(keys)!=part:
                raise ValueError()
        except (TypeError,IndexError,ValueError):
            raise Conflict('Verge 全局脚本的保护段已被修改，未覆盖。')
        text=text[:start]+text[end:]
    if not targets:
        return text
    match=re.fullmatch(r'(?:\s*//[^\n]*\n)*\s*function\s+main\s*\(\s*config\s*(?:,\s*\w+\s*)?\)\s*\{\s*'
                       r'(return\s+config\s*;?)\s*\}\s*',text)
    if not match:
        raise Conflict('Verge 全局脚本不是默认透传脚本，未覆盖。请检查 Script.js。')
    i=match.start(1)
    return text[:i]+block(targets)+text[i:]


def clean(text):
    """Strip our reserved branch before compiling normal in-memory routes."""
    if GROUP not in text and MODE not in text:
        return text
    if GROUP in text:
        subs=control.body(text,'sub-rules')
        subs,count=re.subn(r'(?m)^  '+GROUP+r':\s*\n  (?:  )?- [\'"]?MATCH,REJECT[\'"]?[ \t]*\n','',subs)
        if count!=1:
            raise Conflict('Verge 中的保留子规则有冲突。')
        text=control.replace_block(text,'sub-rules',subs)
        if not subs.strip():
            m=control.block(text,'sub-rules')
            text=text[:m.start()]+text[m.end():]
        kept=[]
        for line in control.body(text,'rules').splitlines(True):
            if GROUP not in line:
                kept.append(line)
            elif not re.fullmatch(r'SUB-RULE,\(PROCESS-PATH,[^,\n]+\),'+GROUP,control.rule_list(line)[0]):
                raise Conflict('Verge 中的保留规则有冲突。')
        text=control.replace_block(text,'rules',''.join(kept))
    if MODE in text:
        def restore(m):
            old=m[1]
            return '' if old=='absent' else 'find-process-mode: '+old+'\n'
        text=re.sub(r'(?m)^'+re.escape(MODE)+r'(always|strict|off|absent)\nfind-process-mode: always\n',restore,text)
    if GROUP in text or MODE in text:
        raise Conflict('Verge 保护段无法安全更新。')
    return text


def cache(text,targets):
    base=clean(text)
    if not targets:
        return base
    base=base.rstrip()+'\n'
    old=re.search(r'(?m)^find-process-mode: *([^\n]+)\n',base)
    if old and old[1].strip() not in ('always','strict','off'):
        raise Conflict('无法识别进程查找设置。')
    lookup=MODE+(old[1].strip() if old else 'absent')+'\nfind-process-mode: always\n'
    base=base[:old.start()]+lookup+base[old.end():] if old else base+lookup
    base=control.replace_block(base,'sub-rules',control.body(base,'sub-rules')+'  '+GROUP+':\n  - MATCH,REJECT\n')
    return control.replace_block(base,'rules',routing.rules(rules(targets))+control.body(base,'rules'))


def replace(file,original,content):
    with NamedTemporaryFile(dir=file.parent,delete=False) as tmp:
        dest=Path(tmp.name)
        try:
            tmp.write(content)
            tmp.close()
            if file.read_bytes()!=original:
                raise Conflict('Verge 正在更新配置，请稍后重试。')
            dest.replace(file)
        finally:
            dest.unlink(missing_ok=True)


def update(file, transform, transaction=None):
    if file.is_symlink() or not file.is_file():
        raise Conflict('找不到可安全更新的 Verge 全局脚本或运行配置。')
    original=file.read_bytes()
    text=original.decode('utf-8-sig').replace('\r\n','\n')
    wanted=transform(text)
    if text==wanted:
        return True
    if transaction is None:
        return False
    if b'\r\n' in original:
        wanted=wanted.replace('\n','\r\n')
    encoding='utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
    content=wanted.encode(encoding)
    replace(file,original,content)
    transaction.callback(replace,file,content,original)
    return True


class Standby:
    def __init__(self, config):
        self.config=config
        self.file=config.parent/'profiles'/'Script.js'

    def install(self,targets,transaction):
        # Fallback must be present before authorizing any residential path.
        update(self.file,lambda s:script(s,targets),transaction)
        update(self.config,lambda s:cache(s,targets),transaction)

    def matches(self,text,targets):
        if not targets:
            return True
        if not update(self.file,lambda s:script(s,targets)):
            return False
        front=control.rule_list(control.body(text,'rules'))[:len(targets)]
        return (front==rules(targets) and re.search(r'(?m)^find-process-mode: always$',text) is not None
                and GROUP in text and GROUP not in clean(text))


def rejected(items,targets):
    if not targets or len(items)<len(targets):
        return False
    for rule,path in zip(items,targets):
        if (rule.get('extra') or {}).get('disabled'):
            return False
        if (rule['type'].lower(),rule.get('payload','').casefold(),rule['proxy'])!=('processpath',path.casefold(),'REJECT'):
            return False
    return True


def close_connections(api,targets):
    wanted={p.casefold() for p in targets}
    failed=set()
    for item in api('/connections')['connections'] or []:
        data=item.get('metadata') or {}
        path=(data.get('processPath') or '').replace('/','\\').casefold()
        if path not in wanted:
            continue
        key=item.get('id','')
        if not re.fullmatch('[A-Za-z0-9-]{1,128}',key):
            raise ValueError('invalid connection id')
        try:
            api('/connections/'+key,method='DELETE')
        except Exception:
            failed.add(key)
    # Peers can disappear between enumeration and deletion. Try all targets first.
    if failed and any(c.get('id') in failed for c in api('/connections')['connections'] or []):
        raise ValueError('could not close all identified flows')
