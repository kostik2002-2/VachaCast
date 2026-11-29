"""Read-only locked dependency query against the public OSV service, retaining RustSec references."""
import concurrent.futures,json,re,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def fetch(url,payload=None):
 data=None if payload is None else json.dumps(payload).encode()
 req=urllib.request.Request(url,data,{'Content-Type':'application/json','User-Agent':'VachaCast-local-audit'})
 with urllib.request.urlopen(req,timeout=25) as r:return json.load(r)
def main():
 packages=[]
 for block in (ROOT/'Cargo.lock').read_text().split('[[package]]')[1:]:
  if 'registry+' not in block:continue
  packages.append({'name':re.search(r'name = "([^"]+)"',block)[1],'version':re.search(r'version = "([^"]+)"',block)[1]})
 result={'source':'https://api.osv.dev/v1/querybatch','packages_queried':len(packages),'findings':[],'complete':False}
 try:
  response=fetch(result['source'],{'queries':[{'package':{'name':p['name'],'ecosystem':'crates.io'},'version':p['version']} for p in packages]})
  assert len(response['results'])==len(packages)
  for package,row in zip(packages,response['results']):
   for vuln in row.get('vulns',[]):
    detail=fetch('https://api.osv.dev/v1/vulns/'+vuln['id'])
    result['findings'].append({'package':package,'id':detail['id'],'summary':detail.get('summary'),'details':detail.get('details'),'affected':detail.get('affected'),'references':detail.get('references'),'modified':detail.get('modified')})
  result['complete']=True
 except Exception as e:result['error_type']=type(e).__name__
 out=ROOT/'private/audit-20261128/dependencies.json';out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2))
 print(json.dumps(result))
if __name__=='__main__':main()
