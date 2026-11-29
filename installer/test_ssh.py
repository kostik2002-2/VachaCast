"""Real loopback SSH transport checks, with ephemeral keys and credentials."""
import http.server
import json
from pathlib import Path
import secrets
import select
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.request
import paramiko
import wizard

class SSHFixture:
    def __init__(self):
        self.key=paramiko.RSAKey.generate(2048)
        self.secret=secrets.token_hex(24)
        self.commands=[]
        self.payloads=[]
        self.transports=[]
        self.forward_ids=set()
        self.files=tempfile.TemporaryDirectory()
        self.client_key=None
        self.password_auth_requests=0
        self.sftp_fail_chmod=False
        self.sftp_fail_site_chmod=False
        self.http=http.server.ThreadingHTTPServer(("127.0.0.1",0),self.handler())
        threading.Thread(target=self.http.serve_forever,daemon=True).start()
        self.listener=socket.socket()
        self.listener.bind(("127.0.0.1",0))
        self.listener.listen()
        self.port=self.listener.getsockname()[1]
        self.stop=threading.Event()
        threading.Thread(target=self.serve,daemon=True).start()
    def handler(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body=b"private-admin-fixture"
                self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def log_message(self,*args):pass
        return Handler
    def serve(self):
        while not self.stop.is_set():
            try:client,_=self.listener.accept()
            except OSError:return
            threading.Thread(target=self.connection,args=(client,),daemon=True).start()
    def connection(self,client):
        fixture=self
        class Server(paramiko.ServerInterface):
            def check_auth_password(self,user,password):
                fixture.password_auth_requests+=1
                return paramiko.AUTH_SUCCESSFUL if fixture.client_key is None and user=="root" and secrets.compare_digest(password,fixture.secret) else paramiko.AUTH_FAILED
            def check_auth_publickey(self,user,key):
                return paramiko.AUTH_SUCCESSFUL if user=="root" and fixture.client_key is not None and key.asbytes()==fixture.client_key.asbytes() else paramiko.AUTH_FAILED
            def get_allowed_auths(self,user):return "publickey" if fixture.client_key is not None else "password"
            def check_channel_request(self,kind,chanid):
                return paramiko.OPEN_SUCCEEDED if kind=="session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
            def check_channel_direct_tcpip_request(self,chanid,origin,destination):
                if destination!=("127.0.0.1",18880):return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
                fixture.forward_ids.add(chanid)
                return paramiko.OPEN_SUCCEEDED
            def check_channel_exec_request(self,channel,command):
                text=command.decode()
                fixture.commands.append(text)
                if getattr(fixture,"hold_exec_ack",False) and "python3 -c" in text:
                    fixture.stop.wait(5)
                threading.Thread(target=fixture.execute,args=(channel,text),daemon=True).start()
                return True
        class Files(paramiko.SFTPServerInterface):
            def local(self,path):
                value=Path(fixture.files.name).joinpath(*Path(path).parts[1:]).resolve()
                if not value.is_relative_to(Path(fixture.files.name).resolve()):
                    raise OSError("outside fixture")
                return value
            def open(self,path,flags,attr):
                import os
                try:
                    fd=os.open(self.local(path),flags,0o600)
                    stream=os.fdopen(fd,"r+b" if flags & os.O_RDWR else "wb" if flags & os.O_WRONLY else "rb")
                    handle=paramiko.SFTPHandle(flags)
                    handle.readfile=handle.writefile=stream
                    return handle
                except OSError:return paramiko.SFTP_FAILURE
            def stat(self,path):
                try:return paramiko.SFTPAttributes.from_stat(self.local(path).stat())
                except OSError:return paramiko.SFTP_NO_SUCH_FILE
            def chattr(self,path,attr):
                if fixture.sftp_fail_chmod or (fixture.sftp_fail_site_chmod and path.endswith("/site.zip")):return paramiko.SFTP_FAILURE
                if attr.st_mode is not None:self.local(path).chmod(attr.st_mode)
                return paramiko.SFTP_OK
            def remove(self,path):
                try:self.local(path).unlink();return paramiko.SFTP_OK
                except OSError:return paramiko.SFTP_FAILURE
            def rmdir(self,path):
                try:self.local(path).rmdir();return paramiko.SFTP_OK
                except OSError:return paramiko.SFTP_FAILURE
        transport=paramiko.Transport(client)
        transport.set_subsystem_handler("sftp",paramiko.SFTPServer,sftp_si=Files)
        self.transports.append(transport);transport.add_server_key(self.key)
        try:
            transport.start_server(server=Server())
            while transport.is_active() and not self.stop.is_set():
                channel=transport.accept(.2)
                if channel is not None and channel.chanid in self.forward_ids:
                    threading.Thread(target=self.forward,args=(channel,),daemon=True).start()
        except (EOFError,OSError,paramiko.SSHException):pass
    def execute(self,channel,command):
        time.sleep(.03)
        try:
            if command=="id -u":
                channel.sendall(b"0\n")
            elif command.startswith("umask 077; mktemp -d /tmp/vachacast-upload."):
                remote="/tmp/vachacast-upload."+secrets.token_hex(8)
                (Path(self.files.name)/remote.lstrip("/")).mkdir(parents=True)
                channel.sendall((remote+"\n").encode())
            elif "python3 -c" in command:
                body=b""
                while True:
                    data=channel.recv(65536)
                    if not data:break
                    body+=data
                if not body:return  # client cancelled before sending the request
                self.payloads.append(json.loads(body))
                channel.sendall((json.dumps({"type":"result","result":{"ok":True,"status":"ready"}})+"\n").encode())
            else:
                channel.send_exit_status(1);return
            channel.send_exit_status(0)
        except (OSError,EOFError):pass
        finally:
            try:channel.close()
            except (OSError,EOFError):pass
    def forward(self,channel):
        try:
            with socket.create_connection(self.http.server_address) as upstream:
                while True:
                    ready,_,_=select.select([upstream,channel],[],[],5)
                    for source,target in [(upstream,channel),(channel,upstream)]:
                        if source in ready:
                            data=source.recv(65536)
                            if not data:return
                            target.sendall(data)
        except (OSError,EOFError):pass
        finally:
            try:channel.close()
            except (OSError,EOFError):pass
    def close(self):
        self.stop.set();self.listener.close()
        for transport in self.transports:transport.close()
        self.http.shutdown();self.http.server_close();self.files.cleanup()

class SSHTests(unittest.TestCase):
    def setUp(self):
        self.fixture=SSHFixture()
        self.temp=tempfile.TemporaryDirectory()
        self.state=mock.patch.object(wizard,"STATE",Path(self.temp.name))
        self.state.start()
    def tearDown(self):
        self.fixture.close();self.state.stop();self.temp.cleanup()
    def connect(self,confirm):
        c=wizard.Connection(confirm)
        try:c.connect("127.0.0.1",self.fixture.port,"root",self.fixture.secret)
        except Exception:c.close();raise
        return c
    def test_encrypted_private_key_login_does_not_send_server_password(self):
        self.fixture.client_key=paramiko.RSAKey.generate(2048)
        key=Path(self.temp.name)/"client_key"
        phrase=secrets.token_urlsafe(20)
        self.fixture.client_key.write_private_key_file(str(key),password=phrase)
        client=wizard.Connection(lambda *args:True)
        try:
            client.connect("127.0.0.1",self.fixture.port,"root",password=secrets.token_hex(20),
                           key=str(key),passphrase=phrase,method="key")
            self.assertEqual(self.fixture.password_auth_requests,0)
        finally:client.close()

    def test_key_only_server_reports_password_method_rejected(self):
        self.fixture.client_key=paramiko.RSAKey.generate(2048)
        client=wizard.Connection(lambda *args:True)
        try:
            with self.assertRaises(paramiko.BadAuthenticationType) as error:
                client.connect("127.0.0.1",self.fixture.port,"root",password=self.fixture.secret,method="password")
            self.assertIn("SSH-ключ",wizard.connection_error_message(error.exception))
            self.assertNotIn(self.fixture.secret,wizard.connection_error_message(error.exception))
        finally:client.close()

    def test_connection_error_messages_do_not_echo_ssh_exception(self):
        value=secrets.token_urlsafe(30)
        for error in [paramiko.AuthenticationException(value),paramiko.SSHException(value),OSError(value)]:
            self.assertNotIn(value,wizard.connection_error_message(error))
        self.assertIn("соединени",wizard.connection_error_message(paramiko.SSHException(value)))

    def test_unknown_host_rejected_without_confirmation(self):
        with self.assertRaises(paramiko.SSHException):self.connect(lambda *args:False)
        self.assertFalse((wizard.STATE/"known_hosts").exists())
    def test_changed_host_is_never_accepted(self):
        c=self.connect(lambda *args:True);c.close()
        self.fixture.key=paramiko.RSAKey.generate(2048)
        called=[]
        with self.assertRaises(paramiko.BadHostKeyException):
            self.connect(lambda *args:called.append(True) or True)
        self.assertFalse(called)
    def test_reinstalled_host_requires_matching_provider_fingerprint(self):
        c=self.connect(lambda *args:True);c.close()
        old=(wizard.STATE/"known_hosts").read_bytes()
        self.fixture.key=paramiko.RSAKey.generate(2048)
        key=wizard.probe_host_key("127.0.0.1",self.fixture.port)
        with self.assertRaises(ValueError):
            wizard.trust_reinstalled_host("127.0.0.1",self.fixture.port,key,"SHA256:wrong")
        self.assertEqual((wizard.STATE/"known_hosts").read_bytes(),old)
        wizard.trust_reinstalled_host("127.0.0.1",self.fixture.port,key,wizard.fingerprint(self.fixture.key))
        c=self.connect(lambda *args:False);c.close()

    def test_changed_server_explicit_accept_happens_before_password(self):
        first=self.connect(lambda *args:True);first.close()
        self.fixture.key=paramiko.RSAKey.generate(2048)
        calls=[]
        def confirmed(host,old,new):
            self.assertEqual(self.fixture.password_auth_requests,1)
            calls.append(host)
            return True
        client=wizard.Connection(lambda *args:True,confirmed)
        try:
            client.connect("127.0.0.1",self.fixture.port,"root",password=self.fixture.secret,method="password")
            self.assertEqual(len(calls),1)
            self.assertEqual(self.fixture.password_auth_requests,2)
        finally:client.close()
        client=self.connect(lambda *args:False);client.close()

    def test_changed_server_decline_sends_no_password_and_preserves_pin(self):
        first=self.connect(lambda *args:True);first.close()
        before=(wizard.STATE/"known_hosts").read_bytes()
        self.fixture.key=paramiko.RSAKey.generate(2048)
        client=wizard.Connection(lambda *args:True,lambda *args:False)
        try:
            with self.assertRaises(paramiko.BadHostKeyException):
                client.connect("127.0.0.1",self.fixture.port,"root",password=self.fixture.secret,method="password")
            self.assertEqual(self.fixture.password_auth_requests,1)
            self.assertEqual((wizard.STATE/"known_hosts").read_bytes(),before)
        finally:client.close()

    def test_another_change_during_reconnect_is_refused(self):
        first=self.connect(lambda *args:True);first.close()
        self.fixture.key=paramiko.RSAKey.generate(2048)
        calls=[]
        def changed_again(*args):
            calls.append(True)
            self.fixture.key=paramiko.RSAKey.generate(2048)
            return True
        client=wizard.Connection(lambda *args:True,changed_again)
        try:
            with self.assertRaises(paramiko.BadHostKeyException):
                client.connect("127.0.0.1",self.fixture.port,"root",password=self.fixture.secret,method="password")
            self.assertEqual(len(calls),1)
            self.assertEqual(self.fixture.password_auth_requests,1)
        finally:client.close()

    def test_sftp_upload_and_failed_upload_cleanup(self):
        import hashlib
        c=self.connect(lambda *args:True)
        assets=Path(self.temp.name)/"assets";assets.mkdir()
        content=secrets.token_bytes(16384)
        (assets/"runtime.tar.gz").write_bytes(content)
        try:
            with mock.patch.object(wizard,"ASSETS",assets):
                remote=c.upload()
                local=Path(self.fixture.files.name)/remote.lstrip("/")/"runtime.tar.gz"
                self.assertEqual(hashlib.sha256(local.read_bytes()).digest(),hashlib.sha256(content).digest())
                c.remove_upload(remote)
                self.assertFalse(local.parent.exists())
                site=assets/"site.zip";site.write_bytes(b"private-site-fixture")
                remote=c.upload(site)
                site_uploaded=Path(self.fixture.files.name)/remote.lstrip("/")/"site.zip"
                self.assertEqual(site_uploaded.read_bytes(),site.read_bytes())
                c.remove_upload(remote)
                self.assertFalse(site_uploaded.parent.exists())
                self.fixture.sftp_fail_site_chmod=True
                with self.assertRaises(OSError):c.upload(site)
                self.assertEqual(list((Path(self.fixture.files.name)/"tmp").iterdir()),[])
                self.fixture.sftp_fail_site_chmod=False
                self.fixture.sftp_fail_chmod=True
                with self.assertRaises(OSError):c.upload()
                self.assertEqual(list((Path(self.fixture.files.name)/"tmp").iterdir()),[])
        finally:c.close()

    def test_secret_uses_encrypted_stdin_and_tunnel_is_loopback(self):
        c=self.connect(lambda *args:True)
        secret=secrets.token_hex(24)
        try:
            result=c.agent("check",{"admin_password":secret})
            self.assertTrue(result["ok"])
            self.assertEqual(self.fixture.payloads[-1]["admin_password"],secret)
            self.assertTrue(all(secret not in cmd and self.fixture.secret not in cmd for cmd in self.fixture.commands))
            tunnel=wizard.start_tunnel(c.client.get_transport())
            try:
                self.assertEqual(tunnel.server_address[0],"127.0.0.1")
                with urllib.request.urlopen("http://127.0.0.1:"+str(tunnel.server_address[1]),timeout=5) as response:
                    self.assertEqual(response.read(),b"private-admin-fixture")
            finally:tunnel.shutdown();tunnel.server_close()
        finally:c.close()

if __name__=="__main__":
    unittest.main()
