"""Offline: replay the saha1 worker session logs (~/.grok/sessions) through the loop guard; saved tokens are estimated from context size per call."""
import json,glob,os,sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))
from pathlib import Path
from roop.engines.loop_guard import scan, LoopGuard, assistant_tool_calls
base=os.path.expanduser('~/.grok/sessions/')
res={}
for run in ['run','run2','run3','run4']:
    rows=[json.loads(l) for l in open(f'/workspace/roop-results-saha1/{run}/results.jsonl')]
    for row in rows:
        t=row['task_id']
        d=base+('/workspace/roop-results-saha1/%s/%s'%(run,t)).replace('/','%2F')
        sess=sorted(x for x in os.listdir(d) if os.path.isdir(d+'/'+x))
        for a,s in zip(row['attempts'],sess):
            p=Path(d,s,'chat_history.jsonl')
            lines=p.read_text().splitlines()
            # approx prompt size per model call: cumulative chars before each assistant msg
            sizes=[];cum=0
            for l in lines:
                if json.loads(l).get('type')=='assistant': sizes.append(cum)
                cum+=len(l)
            stop,g=scan(p)
            n=len(sizes)
            tot=a['input_tokens']
            saved=0
            if stop and n:
                saved=round(tot*sum(sizes[stop.turn:])/max(1,sum(sizes)))
            print(run,t,'att',a['index']+1,a['kind'] or 'pass','turns',n,'tok',tot,'stop',(stop.turn,stop.reason) if stop else None,'saved~',saved)
