"""Signature and transaction tests. Actual Docker and restart tests are separate."""
import importlib.util,json,os,sqlite3,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("agent",Path(__file__).with_name("agent.py"))
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
OLD="sha256:"+"a"*64
class Fake(agent.Agent):
 def __init__(self,root,fail=False):
  self.root=root;self.private=root/"updater";self.private.mkdir()
  (root/"data").mkdir();(root/"site").mkdir();(root/"site/index.html").write_text("owner site")
  self.config={"project":"test-radio","api_url":"http://127.0.0.1:19889","current_version":"0.5.1"}
  (self.private/"config.json").write_text(json.dumps(self.config))
  self.state={};self.calls=[];self.fail=fail
  (root/"compose.json").write_text(json.dumps({"services":{"engine":{"image":"old-tag","environment":{"SAVED":"yes"}},"icecast":{"image":"untouched"},"https":{"image":"untouched"}}}))
  with sqlite3.connect(root/"data/vachacast.sqlite3") as db:
   db.execute("CREATE TABLE sample(value TEXT)");db.execute("INSERT INTO sample VALUES('before')")
 def save(self,stage=None,message=None):
  if stage:self.state["stage"]=stage
  if message:self.state["message"]=message
  agent.atomic(self.private/"state.json",json.dumps(self.state).encode())
 def compose(self,*args,**kw):
  self.calls.append(args)
  if args[0]=="up":
   current=json.loads((self.root/"compose.json").read_text())["services"]["engine"]["image"]
   if current=="new-tag":
    with sqlite3.connect(self.database()) as db:db.execute("UPDATE sample SET value='candidate'")
  return b""
 def health(self,target=None,audio=False):
  if self.fail and target:raise agent.UpdateError("candidate failed")
  return {"healthy":True,"version":target or "0.5.1","paused":False}
class Transactions(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def value(self):
  with sqlite3.connect(self.root/"data/vachacast.sqlite3") as db:return db.execute("SELECT value FROM sample").fetchone()[0]
 def test_success_only_replaces_engine_and_keeps_owner_files(self):
  a=Fake(self.root);a.apply_image("0.6.0","new-tag",{"Image":OLD})
  self.assertEqual(a.state["stage"],"complete");self.assertEqual(a.config["current_version"],"0.6.0")
  cfg=json.loads((self.root/"compose.json").read_text())
  self.assertEqual(cfg["services"]["engine"]["environment"],{"SAVED":"yes"})
  self.assertEqual(cfg["services"]["icecast"]["image"],"untouched")
  self.assertEqual((self.root/"site/index.html").read_text(),"owner site")
  self.assertTrue(all(call[-1]=="engine" for call in a.calls))
  self.assertEqual(self.value(),"candidate")
 def test_failed_candidate_restores_database_and_immutable_image(self):
  a=Fake(self.root,True)
  with patch.object(agent.time,"sleep"),self.assertRaises(agent.UpdateError):a.apply_image("0.6.0","new-tag",{"Image":OLD})
  self.assertEqual(a.state["stage"],"rolled_back");self.assertEqual(self.value(),"before")
  self.assertEqual(json.loads((self.root/"compose.json").read_text())["services"]["engine"]["image"],OLD)
  self.assertEqual(a.config["current_version"],"0.5.1")
 def test_interrupted_transaction_recovers_from_private_journal(self):
  a=Fake(self.root,True)
  with patch.object(agent.time,"sleep"),self.assertRaises(agent.UpdateError):a.apply_image("0.6.0","new-tag",{"Image":OLD})
  backup=next((a.private/"backups").iterdir());a.state["transaction"]=backup.name
  with sqlite3.connect(a.database()) as db:db.execute("UPDATE sample SET value='after-crash'")
  with patch.object(agent,"protected"),patch.object(agent.time,"sleep"):a.recover()
  self.assertEqual(a.state["stage"],"rolled_back");self.assertEqual(self.value(),"before");self.assertNotIn("transaction",a.state)
 def test_request_cannot_supply_a_url_or_follow_symlink(self):
  a=Fake(self.root);channel=self.root/"data/updates";channel.mkdir();a.channel=os.open(channel,os.O_RDONLY|os.O_DIRECTORY)
  try:
   (channel/"request.json").write_text('{"action":"apply","version":"0.6.0","url":"http://attacker.invalid/"}')
   with self.assertRaises(agent.UpdateError):a.read_request()
   outside=self.root/"outside";outside.write_text("unchanged");(channel/"request.json").symlink_to(outside)
   with self.assertRaises(OSError):a.read_request()
   self.assertEqual(outside.read_text(),"unchanged")
  finally:os.close(a.channel)
@unittest.skipUnless(os.name=="posix","Host updater requires Linux file permissions")
class StatusPermissions(unittest.TestCase):
 def test_service_umask_keeps_public_status_readable_and_private_state_protected(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);private=root/"updater";private.mkdir(mode=0o700)
   channel=root/"updates";channel.mkdir(mode=0o755)
   a=object.__new__(agent.Agent);a.private=private;a.state_path=private/"state.json"
   a.config={"current_version":"0.6.0"};a.state={"available_version":"0.6.1"}
   a.channel=os.open(channel,os.O_RDONLY|os.O_DIRECTORY)
   previous=os.umask(0o077)
   try:
    for stage in ["checking","idle"]:
     a.save(stage,"Signed release checked")
     public=channel/"status.json"
     self.assertEqual(public.stat().st_mode&0o777,0o644)
     self.assertEqual(a.state_path.stat().st_mode&0o777,0o600)
     self.assertEqual(json.loads(public.read_text())["available_version"],"0.6.1")
     self.assertEqual(json.loads(public.read_text())["stage"],stage)
    self.assertEqual(sorted(p.name for p in channel.iterdir()),["status.json"])
   finally:os.umask(previous);a.close()
class ReleaseChecks(unittest.TestCase):
 def test_no_published_release_clears_stale_offer_but_other_errors_propagate(self):
  with tempfile.TemporaryDirectory() as folder:
   a=Fake(Path(folder));a.state={"available_version":"0.6.1","manifest":{}}
   error=agent.urllib.error.HTTPError("https://api.github.com/",404,"Not Found",{},None)
   with patch.object(agent,"download",side_effect=error):a.refresh()
   self.assertEqual(a.state["stage"],"idle");self.assertNotIn("available_version",a.state)
   error=agent.urllib.error.HTTPError("https://api.github.com/",503,"Unavailable",{},None)
   with patch.object(agent,"download",side_effect=error),self.assertRaises(agent.urllib.error.HTTPError):a.refresh()
class Signatures(unittest.TestCase):
 def test_real_ed25519_verification_and_rejection(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder);private=p/"key.pem";public=p/"public.pem";raw=p/"input.json";sig=p/"input.sig"
   subprocess.run(["openssl","genpkey","-algorithm","ED25519","-out",str(private)],check=True,capture_output=True)
   subprocess.run(["openssl","pkey","-in",str(private),"-pubout","-out",str(public)],check=True,capture_output=True)
   value={"protocol":1,"version":"0.6.0","runtime_abi":1,"schema":10,"engine_sha256":"a"*64,"engine_bytes":100}
   def sign(v):
    data=json.dumps(v).encode();raw.write_bytes(data)
    subprocess.run(["openssl","pkeyutl","-sign","-inkey",str(private),"-rawin","-in",str(raw),"-out",str(sig)],check=True,capture_output=True)
    return data,sig.read_bytes()
   data,signature=sign(value)
   self.assertEqual(agent.manifest(data,signature,public,p)["version"],"0.6.0")
   with self.assertRaises(agent.UpdateError):agent.manifest(data+b" ",signature,public,p)
   with self.assertRaises(agent.UpdateError):agent.manifest(data,b"0"*64,public,p)
   for invalid in [{**value,"runtime_abi":2},{**value,"engine_url":"https://attacker.invalid/"},{**value,"engine_bytes":10**12}]:
    data,signature=sign(invalid)
    with self.assertRaises(agent.UpdateError):agent.manifest(data,signature,public,p)
 def test_versions_and_https_are_bounded(self):
  for bad in ["../0.6.0","v0.6.0","01.6.0","0.6.0;sh","latest",None]:
   with self.assertRaises(agent.UpdateError):agent.version(bad)
  with self.assertRaises(agent.UpdateError):agent.download("http://radio.example.org/update",100)
if __name__=="__main__":unittest.main(verbosity=2)
