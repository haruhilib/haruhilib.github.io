"""Synchronize the Chinese EPUB folder. Fail closed on incomplete snapshots."""
import os, json, re, sys, hashlib, time, copy, html
from pathlib import Path
import urllib.request as u, urllib.parse as p, urllib.error as e

class Direct(u.HTTPRedirectHandler):
    def redirect_request(self,*args): return None

client = u.build_opener(Direct)
STATE = Path('downloads.json')

def check(ok, why):
    if not ok: raise ValueError(why)

def page_data(folder, page):
    cookie = os.environ['SESSION'].strip()
    check(cookie, 'Missing session')
    data = p.urlencode(dict(task=5, folder_id=folder, pg=page)).encode()
    headers = {'Referer':'https://pc.woozooo.com/mydisk.php', 'User-Agent':'Mozilla/5.0',
               'X-Requested-With':'XMLHttpRequest', 'Cookie':cookie}
    for delay in (1, 3, 0):
        try:
            req = u.Request('https://pc.woozooo.com/doupload.php', data, headers)
            with client.open(req,timeout=15) as res: return json.load(res)
        except (OSError, ValueError):
            if not delay: raise RuntimeError('Transport or response error') from None
            time.sleep(delay)

def listing(folder, fetch=page_data):
    files = {}
    for page in range(1,101):
        doc = fetch(folder,page)
        check(isinstance(doc,dict) and str(doc.get('zt'))=='1','Check login and API schema')
        if str(doc.get('info'))=='0': return files
        items = doc.get('text')
        check(isinstance(items,list) and items,'Missing page')
        for item in items:
            fid, count = str(item.get('id')), str(item.get('downs'))
            check(fid.isdecimal() and count.isdecimal() and fid not in files,'Invalid ID/count or repeated page')
            files[fid]=(html.unescape(item['name_all']),int(count))
    raise ValueError('Too many pages')

def resource(name):
    if name=='README.txt': return None
    if name=='凉宫春日的秘话.epub': return 'special'
    if name=='OFFICAL_FANBOOK_凉宫春日的观测.epub': return 'fanbook'
    m=re.fullmatch(r'\[谷川流\]涼宮春日系列\((\d{2})\).+\.epub',name)
    check(m and name.count('[横]')==int(name.endswith('[横].epub')),'Unmapped name')
    return m[1]+('-h' if name.endswith('[横].epub') else '-v')

def merge(old,live,archive):
    state=copy.deepcopy(old)
    active={}
    seen=set()
    for group in (live,archive):
        for fid,(name,n) in group.items():
            key=resource(name)
            if not key: continue
            tag=hashlib.sha256(fid.encode()).hexdigest()[:24]
            check(tag not in seen,'File in two folders')
            seen.add(tag)
            if group is live:
                check(key not in active,'Ambiguous current file')
                active[key]=tag
            row=state.setdefault(key,{'history':0,'versions':{}})
            check(type(n) is int and n>=row['versions'].get(tag,0),'Counter decreased')
            row['versions'][tag]=n
    for key,row in state.items():
        check(key in active,'Missing current edition')
        check(type(row['history']) is int and row['history']>=0,'Invalid historical import')
        check(set(row['versions'])<=seen,'Old version missing: archive before replacement')
        check(all(tag not in other['versions'] for k,other in state.items() if k!=key for tag in row['versions']),'ID reassigned')
        row['current']=active[key]
        row['total']=row['history']+sum(row['versions'].values())
    return state

def test():
    name='凉宫春日的秘话.epub'
    live={'1':(name,4)}
    first=merge({},live,{})
    assert merge(first,live,{})==first
    first['special']['history']=10
    live['1']=(name,5)
    second=merge(first,{'2':(name,3)},live)
    third=merge(second,{'3':(name,2)},{**live,'2':(name,4)})
    assert third['special']['total']==21
    def reject(fn):
        try: fn()
        except (ValueError,TimeoutError): return
        raise AssertionError('Expected rejection')
    reject(lambda: merge(first,{'1':(name,1)},{}))
    reject(lambda: merge(first,{'2':(name,3)},{}))
    reject(lambda: merge(first,{**live,'2':(name,3)},{}))
    reject(lambda: listing(1,lambda *_: {'zt':0}))
    def timeout(*args): raise TimeoutError()
    reject(lambda: listing(1,timeout))
    assert merge(first,live,{})['special']['total']==15
    print('Offline checks passed')

if __name__=='__main__':
    test()
    if '--sync' in sys.argv:
        old=json.loads(STATE.read_text()) if STATE.exists() else {}
        folder=os.getenv('ARCHIVE','').strip()
        check(not folder or (folder.isdecimal() and folder!='14231183'),'Invalid archive folder')
        result=merge(old,listing(14231183),listing(folder) if folder else {})
        required={f'{n:02}-{d}' for n in range(1,14) for d in 'hv'}|{'special','fanbook'}
        check(required<=result.keys(),'Incomplete baseline')
        print('Resources:',len(result),'Total:',sum(r['total'] for r in result.values()))
        tmp=STATE.with_suffix('.tmp')
        tmp.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
        tmp.replace(STATE)
