"""Simple installer input and actual Tk navigation; no user's server touched."""
import ipaddress
import secrets
import socket
import sys
import tkinter as tk
import unittest
from unittest import mock
import setup_helpers as helpers
import simple_wizard

class DomainTests(unittest.TestCase):
    def test_root_url_and_idna(self):
        self.assertEqual(helpers.radio_domain(" https://radio.example.org/ "), "radio.example.org")
        self.assertEqual(helpers.radio_domain("радио.рф"), "xn--80aimyg.xn--p1ai")
    def test_paths_credentials_ports_and_private_domains_refused(self):
        for name in ["https://radio.example.org/test", "https://u:p@radio.example.org/",
                     "https://radio.example.org:443/", "127.0.0.1", "radio.test", "", "a.org\n{x}"]:
            with self.subTest(value=name), self.assertRaises((ValueError, helpers.site_support.SiteError)):
                helpers.radio_domain(name)
    def test_dns_missing_old_aaaa_and_ready(self):
        def rows(values):
            return [(socket.AF_INET6 if ":" in x else socket.AF_INET, socket.SOCK_STREAM, 6, "", (x,443)) for x in values]
        with mock.patch.object(helpers.socket, "getaddrinfo", side_effect=socket.gaierror):
            self.assertEqual(helpers.dns_report("radio.example.org", ["192.0.2.1"])["state"], "missing")
        with mock.patch.object(helpers.socket, "getaddrinfo", return_value=rows(["192.0.2.1","2001:db8::bad"])):
            self.assertEqual(helpers.dns_report("radio.example.org", ["192.0.2.1"])["state"], "wrong_address")
        with mock.patch.object(helpers.socket, "getaddrinfo", return_value=rows(["192.0.2.1"])):
            self.assertTrue(helpers.dns_report("radio.example.org", ["192.0.2.1"])["ok"])

@unittest.skipUnless(sys.platform=="win32", "Actual Windows Tk")
class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.app=simple_wizard.SimpleWizard(self.root)
        self.dialog=mock.patch.object(simple_wizard.messagebox,"showerror")
        self.error=self.dialog.start()
    def tearDown(self):
        self.dialog.stop()
        self.root.update_idletasks()
        for timer in self.root.tk.splitlist(self.root.tk.call("after","info")):
            self.root.after_cancel(timer)
        self.root.destroy()
    def visible_footer(self):
        self.root.update()
        button=self.app.next
        self.assertTrue(button.winfo_ismapped())
        self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),self.root.winfo_rooty()+self.root.winfo_height())
    def test_five_steps_default_site_no_byte_jargon_and_ack_reset(self):
        a=self.app
        self.visible_footer()
        self.assertIs(a.body, a.plain_body)
        self.assertFalse(a.canvas.winfo_ismapped())
        self.assertFalse(a.back.winfo_ismapped())
        a.agreed.set(True);a.connection_page();self.visible_footer()
        self.assertTrue(a.canvas.winfo_ismapped())
        self.assertTrue(a.back.winfo_ismapped())
        a.back.invoke();self.visible_footer()
        self.assertFalse(a.canvas.winfo_ismapped())
        self.assertFalse(a.back.winfo_ismapped())
        a.connection_page();self.visible_footer()
        self.assertEqual(a.fields["user"].get(),"root")
        self.assertEqual(a.fields["port"].get(),"22")
        self.assertEqual(len(a.login_entries),1)
        a.fields["host"].set("192.0.2.1")
        report=dict(ok=True,os="Ubuntu 24.04",available_ram_mib=2048,free_disk_gib=20,warnings=[],errors=[],docker_present=False)
        a.checked(report);a.settings_page();a.fields["domain"].set("https://radio.example.org/")
        a.config={"server_ips":["192.0.2.1"]}
        good=dict(ok=True,message="DNS готов",help="Можно продолжать",ipv4=["192.0.2.1"],ipv6=[])
        a.connection=mock.Mock()
        a.connection.agent.return_value=good
        a.worker=lambda work,done:done(work())
        a.check_domain();self.assertEqual(a.domain_checked,"radio.example.org");self.visible_footer()
        a.access_page();self.visible_footer()
        self.assertGreaterEqual(len(a.fields["admin"].get()),24)
        self.assertFalse(a.saved_password.get())
        a.site_page();self.error.assert_called_once()
        a.saved_password.set(True);a.site_page();self.visible_footer()
        self.assertEqual(a.site_choice.get(),"default")
        a.connection.agent.return_value=report
        a.review();self.visible_footer()
        self.assertEqual(a.config["domain"],"radio.example.org")
        self.assertEqual(a.config["site_url"],"")
        self.assertEqual(a.fields["site"].get(),"")
        self.assertFalse(a.public_agreed.get())
        a.fields["admin"].set(secrets.token_urlsafe(24));self.assertFalse(a.saved_password.get())
        a.connection=None
    def test_server_fields_are_frozen_during_network_operation(self):
        import threading
        import time
        a=self.app;a.agreed.set(True);a.connection_page()
        released=threading.Event()
        a.worker(lambda: released.wait(2),lambda _:None)
        try:
            self.assertTrue(a.login_entries[0].instate(["disabled"]))
            self.assertTrue(a.next.instate(["disabled"]))
            self.assertEqual(a.back.winfo_manager(), "")
        finally:
            released.set()
        deadline=time.monotonic()+3
        while a.busy:
            self.assertLess(time.monotonic(),deadline)
            self.root.update()
        self.assertFalse(a.login_entries[0].instate(["disabled"]))
        self.assertEqual(a.back.winfo_manager(), "pack")

    def test_first_install_has_no_identity_question_or_key_jargon(self):
        a=self.app;a.agreed.set(True);a.connection_page()
        self.assertTrue(a.confirm_host("192.0.2.1",object()))
        self.assertTrue(a.events.empty())
        strings=[]
        def labels(parent):
            for widget in parent.winfo_children():
                try:strings.append(str(widget.cget("text")))
                except tk.TclError:pass
                labels(widget)
        labels(a.body)
        text=" ".join(strings).lower()
        self.assertNotRegex(text,r"\bключ\w*\b")
        for term in ["отпечат","sha256","ssh","консоль"]:
            self.assertNotIn(term,text)
        with mock.patch.object(simple_wizard.messagebox,"askyesno",return_value=True) as dialog:
            self.assertTrue(a.ask_changed_server("192.0.2.1"))
            text=" ".join(dialog.call_args.args).lower()
            for term in ["отпечат","sha256","ssh","консоль"]:
                self.assertNotIn(term,text)
            self.assertEqual(dialog.call_args.kwargs["default"],"no")

    def test_close_cancels_read_only_wait_but_keeps_installation_running(self):
        a=self.app;a.busy=True;a.connection=mock.Mock()
        with mock.patch.object(self.root,"destroy") as destroy:
            a.close()
            destroy.assert_called_once()
            a.connection.close.assert_called_once()
            a.connection.reset_mock();destroy.reset_mock();a.installing=True
            with mock.patch.object(simple_wizard.messagebox,"showinfo"):
                a.close()
            destroy.assert_not_called();a.connection.close.assert_not_called()
        a.connection=None;a.busy=False;a.installing=False

    def wait_for_worker(self):
        import time
        deadline = time.monotonic() + 3
        while self.app.busy:
            self.assertLess(time.monotonic(), deadline, "Worker did not finish")
            self.root.update()

    def test_dns_success_real_worker_enables_continue_and_clears_waiting_note(self):
        a = self.app
        a.fields["domain"].set("https://radio.example.org")
        a.settings_page()
        a.config = {"server_ips": ["192.0.2.1"]}
        a.connection = mock.Mock()
        a.connection.agent.return_value = dict(ok=True, message="DNS готов",
            help="Можно продолжать", ipv4=["192.0.2.1"], ipv6=[])
        a.next.invoke()
        self.assertTrue(a.next.instate(["disabled"]))
        self.wait_for_worker()
        self.assertEqual(a.domain_checked, "radio.example.org")
        self.assertEqual(a.note.get(), "")
        self.assertFalse(a.next.instate(["disabled"]))
        self.assertFalse(a.back.instate(["disabled"]))
        a.next.invoke()
        self.assertEqual(a.title.cget("text"), "3 из 5. Доступ к управлению радио")
        self.error.assert_not_called()
        a.connection = None

    def test_dns_not_ready_real_worker_enables_retry_and_navigation(self):
        a = self.app
        a.fields["domain"].set("radio.example.org")
        a.settings_page()
        a.config = {"server_ips": ["192.0.2.1"]}
        a.connection = mock.Mock()
        for state in ("missing", "wrong_address", "timeout"):
            with self.subTest(state=state):
                a.connection.agent.return_value = dict(ok=False, state=state,
                    message="DNS пока не готов", help="Проверьте ещё раз",
                    ipv4=[], ipv6=[])
                a.next.invoke()
                self.wait_for_worker()
                self.assertIsNone(a.domain_checked)
                self.assertEqual(a.note.get(), "")
                self.assertEqual(a.next.cget("text"), "Проверить ещё раз")
                self.assertFalse(a.next.instate(["disabled"]))
                self.assertFalse(a.back.instate(["disabled"]))
                self.assertEqual(a.title.cget("text"), "2 из 5. Подключим домен")
        self.assertEqual(a.connection.agent.call_count, 3)
        self.error.assert_not_called()
        a.connection = None

    def test_success_opens_management_and_closes_after_three_seconds(self):
        import time
        a = self.app
        a.connection = mock.Mock()
        result = dict(status="ready", domain="radio.example.org",
                      site_url="https://radio.example.org",
                      admin_url="https://radio.example.org/admin/")
        with mock.patch.object(simple_wizard.webbrowser, "open", return_value=True) as opened, \
             mock.patch.object(self.root, "destroy") as destroyed:
            started = time.monotonic()
            a.finished(result)
            self.root.update()
            self.assertFalse(a.back.winfo_ismapped())
            opened.assert_called_once_with(result["admin_url"])
            self.assertIn("3 секунды", " ".join(str(child.cget("text")) for child in a.body.winfo_children()
                          if isinstance(child, simple_wizard.ttk.Label)))
            while time.monotonic() - started < 2.8:
                self.root.update()
            destroyed.assert_not_called()
            while not destroyed.called:
                self.assertLess(time.monotonic() - started, 4)
                self.root.update()
            self.assertGreaterEqual(time.monotonic() - started, 3)
            destroyed.assert_called_once()
            a.connection.close.assert_called_once()
        a.connection = None

    def test_failed_result_does_not_open_browser_or_close_window(self):
        with mock.patch.object(simple_wizard.webbrowser, "open") as opened, \
             mock.patch.object(self.root, "destroy") as destroyed:
            with self.assertRaises(RuntimeError):
                self.app.finished(dict(status="failed"))
            self.assertFalse(hasattr(self.app, "auto_close_timer"))
            opened.assert_not_called()
            destroyed.assert_not_called()

    def test_dns_edit_requires_recheck(self):
        a=self.app
        a.fields["domain"].set("radio.example.org");a.settings_page()
        a.domain_checked="radio.example.org"
        a.fields["domain"].set("other.example.org")
        self.assertIsNone(a.domain_checked)
        a.access_page();self.error.assert_called_once()
    def test_extra_ssh_options_footer(self):
        a=self.app;a.agreed.set(True);a.connection_page();a.toggle_connection_options()
        for method in ("password","key","auto"):
            a.auth_method.set(method);a.credentials_page();self.visible_footer()

if __name__=="__main__":unittest.main()
