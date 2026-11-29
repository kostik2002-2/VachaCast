"""Isolated security and composition tests; never contact a user's server."""
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remote_agent as agent
import wizard

class InstallerTests(unittest.TestCase):
    def test_password_limits_and_controls(self):
        for value in ["short", "x"*257, "x"*24+"\n", "x"*24+"\x7f"]:
            with self.assertRaises(agent.InstallError): agent.validate_password(value)
        for value in ["x"*24, "пароль"*5, "z"*256, "x"*24+"$'=\"\\"]:
            self.assertEqual(agent.validate_password(value), value)

    def test_domain_cannot_inject_config(self):
        for value in ["https://radio.example", "radio.example:443", "radio.example/evil",
                      "x.example\nreverse_proxy evil", "*.example.com", "127.0.0.1", "-x.example"]:
            with self.assertRaises(agent.InstallError): agent.domain_name(value)
        self.assertEqual(agent.domain_name("радио.рф"), "xn--80aimyg.xn--p1ai")

    def test_connection_input(self):
        for host, port, user in [("-oProxyCommand=x",22,"root"),("a/b",22,"root"),("a",0,"root"),
                                  ("a",22,"root;id"),("a",22,"root\n")]:
            with self.assertRaises(ValueError): wizard.validate_connection(host,port,user)
        self.assertEqual(wizard.validate_connection("2001:db8::1","2222","radio"),2222)

    def test_compose_is_bounded_and_private(self):
        for domain in ["", "radio.example"]:
            config=agent.compose_config(domain,ipaddress.ip_network("172.30.250.0/28"))
            self.assertEqual(config["name"],"vachacast")
            for name, service in config["services"].items():
                self.assertEqual(service["user"],"10001:10001")
                self.assertEqual(service["cap_drop"],["ALL"])
                self.assertTrue(service["read_only"])
                self.assertGreater(service["pids_limit"],0)
                self.assertNotIn("network_mode",service)
                self.assertNotIn("/var/run/docker.sock",json.dumps(service))
                if name!="https":
                    self.assertTrue(all(p.startswith("127.0.0.1:") for p in service["ports"]))
            engine=config["services"]["engine"]
            self.assertEqual(engine["env_file"][0]["format"],"raw")
            self.assertIn("/api/status",engine["healthcheck"]["test"][-1])
            self.assertNotIn("/healthz",engine["healthcheck"]["test"][-1])

    def test_assigned_public_ipv6_is_allowed_without_trusting_private_addresses(self):
        rows=[{"addr_info":[{"local":"2606:4700::1111"},{"local":"10.0.0.1"}]}]
        with mock.patch.object(agent,"run",return_value=json.dumps(rows)):
            self.assertEqual(agent.server_addresses({"server_ips":["192.0.2.1"]}),
                             ["192.0.2.1","2606:4700::1111"])
        with mock.patch.object(agent,"run",side_effect=FileNotFoundError):
            self.assertEqual(agent.server_addresses({"server_ips":["192.0.2.1"]}),["192.0.2.1"])

    def test_occupied_port_is_rejected(self):
        with socket.socket() as s:
            s.bind(("0.0.0.0",0))
            self.assertFalse(agent.free_port(s.getsockname()[1]))

    def test_ipv6_only_listener_is_rejected(self):
        if not socket.has_ipv6:self.skipTest("IPv6 unavailable")
        try:
            s=socket.socket(socket.AF_INET6)
            s.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
            s.bind(("::",0))
        except OSError:
            self.skipTest("IPv6 bind unavailable")
        try:self.assertFalse(agent.free_port(s.getsockname()[1]))
        finally:s.close()

    def archive(self,path,name,kind=None):
        with tarfile.open(path,"w:gz") as tar:
            member=tarfile.TarInfo(name)
            if kind:
                member.type=kind;member.linkname="/etc/passwd"
                tar.addfile(member)
            else:
                content=bytearray(20);content[:5]=b"\x7fELF\x02";content[18:20]=b"\x3e\x00"
                member.size=len(content);tar.addfile(member,io.BytesIO(content))

    def test_archive_traversal_links_and_hash(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);dest=root/"dest";dest.mkdir();archive=root/"a.tgz"
            for name,kind in [("../escape",None),("/etc/passwd",None),
                              ("artifacts/link",tarfile.SYMTYPE),("site/config",None),
                              ("artifacts/hard",tarfile.LNKTYPE)]:
                self.archive(archive,name,kind)
                with self.assertRaises(agent.InstallError):
                    agent.extract_runtime(archive,dest,hashlib.sha256(archive.read_bytes()).hexdigest())
            self.archive(archive,"artifacts/vachacast-engine")
            with self.assertRaises(agent.InstallError): agent.extract_runtime(archive,dest,"0"*64)
            agent.extract_runtime(archive,dest,hashlib.sha256(archive.read_bytes()).hexdigest())
            self.assertTrue((dest/"artifacts/vachacast-engine").is_file())
            self.assertFalse((root/"escape").exists())

    def test_no_install_without_confirmation(self):
        report={"ok":True,"docker_present":True}
        with mock.patch.object(agent,"preflight",return_value=report):
            with self.assertRaises(agent.InstallError):
                agent.install({"admin_password":"x"*24,"confirmed":False})

    def test_no_install_when_preflight_fails(self):
        with mock.patch.object(agent,"preflight",return_value={"ok":False,"errors":["occupied"]}):
            with self.assertRaisesRegex(agent.InstallError,"occupied"):
                agent.install({"admin_password":"x"*24,"confirmed":True})

if __name__=="__main__":
    unittest.main()
