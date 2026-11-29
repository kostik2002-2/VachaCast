"""Windows Tk field editing and authentication presentation; no remote server."""
import secrets
import sys
import tkinter as tk
from tkinter import ttk
import unittest
import wizard

@unittest.skipUnless(sys.platform == "win32", "Windows Tk interaction checks")
class EditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.geometry("820x650+60+50")
        cls.original_clipboard = None
        try:
            cls.original_clipboard = cls.root.clipboard_get()
        except tk.TclError:
            pass
        cls.fixture_values = set()
    @classmethod
    def tearDownClass(cls):
        # Preserve any newer clipboard entry made by the user during the checks.
        try:
            current = cls.root.clipboard_get()
            if current in cls.fixture_values and cls.original_clipboard is not None:
                cls.root.clipboard_clear()
                cls.root.clipboard_append(cls.original_clipboard)
                cls.root.update()
        except tk.TclError:
            pass
        cls.original_clipboard = None
        cls.root.destroy()
    def setUp(self):
        for widget in self.root.winfo_children():
            widget.destroy()
        self.entry = ttk.Entry(self.root)
        self.entry.pack()
        self.paste = wizard.configure_entry_editing(self.entry)
        self.value = "  Проверка вставки " + secrets.token_hex(6)
        self.fixture_values.add(self.value)
        self.root.clipboard_clear()
        self.root.clipboard_append(self.value)
        self.root.update()
        self.entry.focus_force()
        self.root.update()
    def tearDown(self):
        self.root.update()
        for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(timer)

    def test_mouse_paste_unicode_and_spaces(self):
        ttk.Button(self.root, text="Вставить", command=self.paste).invoke()
        self.root.update()
        self.assertEqual(self.entry.get(), self.value)
        self.assertTrue(self.entry.bind("<Button-3>"))
        menu = next(w for w in self.entry.winfo_children() if isinstance(w, tk.Menu))
        self.entry.delete(0, "end")
        menu.invoke(2)
        self.assertEqual(self.entry.get(), self.value)
    def test_physical_ctrl_v_and_select_all_replace_once(self):
        self.entry.insert(0, "replace-this")
        self.entry.event_generate("<Control-KeyPress>", keycode=65)
        self.entry.event_generate("<Control-KeyPress>", keycode=86)
        self.root.update()
        self.assertEqual(self.entry.get(), self.value)
        self.entry.delete(0, "end")
        self.entry.event_generate("<Shift-Insert>")
        self.assertEqual(self.entry.get(), self.value)
    def test_masked_field_accepts_exact_clipboard_value(self):
        self.entry.config(show="*")
        self.paste()
        self.assertEqual(self.entry.get(), self.value)
        self.assertEqual(self.entry.cget("show"), "*")
    def test_login_modes_and_footer_visible(self):
        for widget in self.root.winfo_children():
            widget.destroy()
        app = wizard.Wizard(self.root)
        app.agreed.set(True)
        for method in ["password", "key", "auto"]:
            app.auth_method.set(method)
            app.connection_page()
            self.root.update()
            self.assertTrue(app.next.winfo_ismapped())
            self.assertLessEqual(app.next.winfo_rooty()+app.next.winfo_height(),
                                 self.root.winfo_rooty()+self.root.winfo_height())
            if method != "auto":
                self.assertTrue(app.login_entries)
                app.show_ssh_password.set(False); app.toggle_ssh_password()
                self.assertTrue(app.login_entries[0].cget("show"))
        app.site_page()
        self.root.update()
        self.assertTrue(app.next.winfo_ismapped())

if __name__ == "__main__":
    unittest.main()
