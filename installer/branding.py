"""Bootstrap styling and original VachaCast brand assets for the desktop wizard."""
import ctypes
from pathlib import Path
import sys
import tkinter as tk
from PIL import Image, ImageTk
import ttkbootstrap

def brand_asset(name):
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "brand" / name
    return Path(__file__).resolve().parents[1] / "admin" / "brand" / name

def apply(root):
    # The application has one root; separate Tk interpreters are used by GUI tests.
    previous = ttkbootstrap.Style.get_instance()
    if previous is not None and previous.master.tk is not root.tk:
        ttkbootstrap.Style.instance = None
    style = ttkbootstrap.Style(theme="litera")
    style.configure(".", font=("Segoe UI", 10))
    style.configure("TFrame", background="#ffffff")
    style.configure("TLabel", background="#ffffff", foreground="#26364e")
    style.configure("Shell.TFrame", background="#f3f6fb")
    style.configure("Title.TLabel", background="#f3f6fb", foreground="#10213d", font=("Segoe UI", 19, "bold"))
    style.configure("Hint.TLabel", foreground="#687991", font=("Segoe UI", 9))
    style.configure("Note.TLabel", background="#f3f6fb", foreground="#526680")
    root.configure(background="#f3f6fb")
    with Image.open(brand_asset("vachacast-logo.png")) as source:
        logo = source.convert("RGBA")
        logo.thumbnail((216, 72), Image.Resampling.LANCZOS)
        root.brand_logo = ImageTk.PhotoImage(logo, master=root)
    with Image.open(brand_asset("vachacast-icon.png")) as source:
        root.brand_icons = [ImageTk.PhotoImage(source.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS), master=root)
                            for size in (16, 32, 48, 128)]
    root.iconphoto(True, *root.brand_icons)
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VachaCast.Setup")
        ico = brand_asset("vachacast.ico")
        if ico.is_file():
            root.iconbitmap(str(ico))
    return style
