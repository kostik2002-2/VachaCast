"""Deadlines use a real local SSH fixture; never contact a user's VPS."""
import tempfile,threading,time,unittest
from pathlib import Path
from unittest import mock
import wizard,setup_helpers
from test_ssh import SSHFixture

class DeadlineTests(unittest.TestCase):
    def test_absolute_deadline_does_not_wait_for_progress_forever(self):
        release=threading.Event();cancelled=[]
        started=time.monotonic()
        try:
            with self.assertRaisesRegex(RuntimeError,"не ответил вовремя"):
                wizard.bounded_operation(lambda:release.wait(5),.15,lambda:cancelled.append(True))
            self.assertLess(time.monotonic()-started,1)
            self.assertEqual(cancelled,[True])
        finally:release.set()

    def test_dns_timeout_does_not_claim_record_missing(self):
        with mock.patch.object(setup_helpers,"resolve_addresses",side_effect=TimeoutError):
            value=setup_helpers.dns_report("radio.example.org",["192.0.2.1"])
        self.assertFalse(value["ok"]);self.assertEqual(value["state"],"timeout")
        self.assertIn("менять не нужно",value["help"])

    def test_real_ssh_silent_dns_is_cancelled_and_transport_closed(self):
        fixture=SSHFixture();original=fixture.execute
        def stalled(channel,command):
            if "python3 -c" in command:
                fixture.stop.wait(5)
                try:channel.close()
                except (OSError,EOFError):pass
            else:original(channel,command)
        fixture.execute=stalled
        with tempfile.TemporaryDirectory() as folder,mock.patch.object(wizard,"STATE",Path(folder)):
            client=wizard.Connection(lambda *args:True)
            try:
                client.connect("127.0.0.1",fixture.port,"root",password=fixture.secret,method="password")
                real=wizard.bounded_operation;limits=[]
                def shortened(work,seconds,cancel):
                    limits.append(seconds);return real(work,.2,cancel)
                with mock.patch.object(wizard,"bounded_operation",side_effect=shortened):
                    started=time.monotonic()
                    with self.assertRaisesRegex(RuntimeError,"не ответил вовремя"):
                        client.agent("dns",{})
                    self.assertLess(time.monotonic()-started,2)
                self.assertEqual(limits,[25])
                self.assertIsNone(client.client.get_transport())
            finally:client.close();fixture.close()

    def test_exec_acknowledgement_stall_also_has_absolute_deadline(self):
        fixture=SSHFixture();fixture.hold_exec_ack=True
        with tempfile.TemporaryDirectory() as folder,mock.patch.object(wizard,"STATE",Path(folder)):
            client=wizard.Connection(lambda *args:True)
            try:
                client.connect("127.0.0.1",fixture.port,"root",password=fixture.secret,method="password")
                real=wizard.bounded_operation
                with mock.patch.object(wizard,"bounded_operation",side_effect=lambda work,seconds,cancel:real(work,.2,cancel)):
                    started=time.monotonic()
                    with self.assertRaisesRegex(RuntimeError,"не ответил вовремя"):
                        client.agent("dns",{})
                    self.assertLess(time.monotonic()-started,2)
                self.assertIsNone(client.client.get_transport())
            finally:client.close();fixture.close()

if __name__=="__main__":unittest.main()
