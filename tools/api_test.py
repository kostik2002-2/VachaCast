"""Validate real API contracts, queue stability and private-file isolation."""
import argparse,concurrent.futures,json,time,urllib.error,urllib.request
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--url',default='http://127.0.0.1:19880/');a=p.parse_args()
 schema=json.loads((ROOT/'config/api.schema.json').read_text());report={'url':a.url,'passed':False,'routes':[]}
 def request(path):
  started=time.monotonic()
  with urllib.request.urlopen(a.url+path,timeout=10) as r:return r.status,dict(r.headers),r.read(),time.monotonic()-started
 for route,name in [('api/nowplaying','Nowplaying'),('api/nowplaying/pomexa','Nowplaying'),('api/history','History'),('api/upcoming','Upcoming'),('api/listeners','Listeners'),('api/status','Status')]:
  status,headers,body,elapsed=request(route);data=json.loads(body)
  validator=Draft202012Validator({**schema,'$ref':'#/$defs/'+name});validator.validate(data)
  assert status==200 and headers.get('cache-control',headers.get('Cache-Control'))=='no-store'
  report['routes'].append({'route':route,'schema':name,'elapsed_seconds':elapsed})
 def poll(_):
  data=json.loads(request('api/nowplaying')[2]);return (data['now_playing']['played_at'],[(r['id'],r['song']['id'],r['played_at']) for r in data['upcoming']])
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(poll,range(100)))
 groups={}
 for key,queue in results:
  if key in groups:assert groups[key]==queue,'GET changed a queue within the same current play'
  groups[key]=queue
 report['stable_queue_requests']=len(results);report['observed_current_plays']=len(groups)
 now=json.loads(request('api/nowplaying')[2]);song=now['now_playing']['song'];art=song['art'];assert art.startswith('/')
 art_result=request(art.lstrip('/'));assert art_result[0]==200 and len(art_result[2])>100
 report['current_cover_bytes']=len(art_result[2]);report['current_artist']=song['artist'];report['current_title']=song['title']
 forbidden=['private/runtime.env','data/vachacast.sqlite3','.env','admin','api/settings','hls/%2e%2e/%2e%2e/private/runtime.env']
 for path in forbidden:
  try:r=request(path);raise AssertionError((path,r[0]))
  except urllib.error.HTTPError as e:assert e.code==404,(path,e.code)
 report['private_paths_return_404']=forbidden
 _,_,body,_=request('future.json');future=json.loads(body);assert isinstance(future,list) and len(future)<=10
 for item in future:Draft202012Validator({**schema,'$ref':'#/$defs/PlannedPlay'}).validate(item)
 report['passed']=True;(ROOT/'private/api-tests.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
if __name__=='__main__':main()
