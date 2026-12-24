"""Numer wersji w stopce (menu: aktualizacje, folder danych) i przycisk gotowej aktualizacji."""

from __future__ import annotations

import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import lmu_paths
import lmu_theme
import lmu_update
from lmu_version import VERSION

FIRST_CHECK_MS = 3_000
NEXT_CHECK_MS = 6 * 3600 * 1000


class Updates:
    """Dziala tylko w zainstalowanej aplikacji; ze zrodel aktualizuje sie przez git."""

    def __init__(self, app, header, foot):
        self.app = app
        self.ready = None           # (wersja, sciezka sprawdzonego instalatora)
        self.checking = False
        self.auto = tk.BooleanVar(app.root, value=app.settings.get("auto_update") is not False)
        self.button = ttk.Button(header, style="Accent.TButton", command=self.restart)
        self.link = ttk.Button(foot, text=f"v{VERSION} ▾", style="Link.TButton", command=self._menu)
        if not lmu_paths.FROZEN:
            return
        self.link.pack(side="right")
        lmu_update.clean()
        if "--update-failed" in sys.argv:
            app.log("ERROR: the update was not installed, the previous version still works "
                    f"(details: {lmu_update.FOLDER / 'install.log'})")
        app.root.after(FIRST_CHECK_MS, self._auto_check)
        if lmu_paths.chosen() is None:
            app.root.after(300, self._ask_old_folder)

    # ------------------------------------------------------------ menu
    def _menu(self):
        m = tk.Menu(self.app.root, tearoff=False, background=lmu_theme.CARD, foreground=lmu_theme.TEXT,
                    selectcolor=lmu_theme.TEXT)
        if self.ready:
            m.add_command(label=f"Restart and update to {self.ready[0]}", command=self.restart)
        else:
            m.add_command(label="Check for updates", command=lambda: self.check(manual=True),
                          state="disabled" if self.checking else "normal")
        m.add_checkbutton(label="Update automatically", variable=self.auto, command=self._auto_changed)
        m.add_command(label="What's new", command=lambda: webbrowser.open(lmu_update.PAGE))
        m.add_separator()
        m.add_command(label="Change data folder…", command=self.pick_folder)
        m.tk_popup(self.link.winfo_rootx(), self.link.winfo_rooty())

    def _auto_changed(self):
        self.app.settings["auto_update"] = self.auto.get()
        self.app.save_settings()

    # ------------------------------------------------------------ sprawdzanie i pobieranie
    def _auto_check(self):
        if self.auto.get() and not self.ready:
            self.check()
        self.app.root.after(NEXT_CHECK_MS, self._auto_check)

    def check(self, manual=False):
        if self.checking:
            return
        if self.app._recording():
            if manual:
                messagebox.showinfo("Updates", "Stop the recording first.")
            return
        self.checking = True
        if manual:
            self.app.set_status("Checking for updates…")

        def work():
            try:
                new = lmu_update.check()
                if new:
                    self.app.q.put(("log", f"downloading version {new['version']}"))
                    # nagrywanie ma pierwszenstwo przed pobieraniem
                    new["path"] = lmu_update.download(new, stop=self.app._recording)
                self.app.q.put(("update", new, None, manual))
            except Exception as e:
                self.app.q.put(("update", None, e, manual))
        threading.Thread(target=work, daemon=True).start()

    def done(self, new, error, manual):
        self.checking = False
        if new:
            self.ready = (new["version"], new["path"])
            self.button.configure(text=f"Restart and update to {new['version']}")
            self.button.pack(side="right", padx=8, pady=(12, 0), after=self.app.pill)
            self.app.log(f"version {new['version']} is ready to install")
            if manual:
                self.app.set_status(f"Version {new['version']} is ready to install.")
        elif isinstance(error, lmu_update.Stopped):
            self.app.log("update download stopped: recording has priority")
        elif error:
            self.app.log(f"update check failed: {error}")
            if manual:
                self.app.set_status("Could not check for updates.")
                messagebox.showerror("Updates", f"Could not check for updates.\n\n{error}")
        elif manual:
            self.app.set_status("Ready.")
            messagebox.showinfo("Updates", f"You have the latest version ({VERSION}).")

    # ------------------------------------------------------------ instalacja
    def _idle(self):
        if self.app._recording():
            messagebox.showinfo("Updates", "Stop the recording first.")
        elif self.app.busy:
            messagebox.showinfo("Updates", "Wait for the current task to finish.")
        else:
            return True
        return False

    def restart(self):
        if self.ready and self._idle():
            self.app.remember_place()
            if self._install(relaunch=True):
                self.app.voice.stop()
                self.app.root.destroy()

    def on_exit(self):
        """Pobrana aktualizacja instaluje sie po zamknieciu okna; nastepny start to nowa wersja."""
        if self.ready and self.auto.get():
            self._install(relaunch=False)

    def _install(self, relaunch):
        try:
            lmu_update.install(self.ready[1], relaunch)
            return True
        except OSError as e:
            self.app.log(f"ERROR: {e}")
            if relaunch:
                messagebox.showerror("Updates", f"Could not start the installer.\n\n{e}")
            return False

    # ------------------------------------------------------------ folder danych
    def _ask_old_folder(self):
        if messagebox.askyesno(
                "Recordings", "Do you already have recordings from an earlier version of this program?\n\n"
                              "Yes: point to its folder and the app will keep using it.\n"
                              "No: the app starts with an empty library."):
            self.pick_folder()
        else:
            lmu_paths.choose(lmu_paths.DATA)

    def pick_folder(self):
        if not self._idle():
            return
        picked = filedialog.askdirectory(parent=self.app.root, initialdir=str(lmu_paths.DATA), mustexist=True)
        if not picked:
            return
        folder = lmu_paths.as_data_folder(picked)
        if folder == lmu_paths.DATA and lmu_paths.chosen():
            return
        if not (folder / "records").is_dir() and not messagebox.askyesno(
                "Recordings", f"There are no recordings in this folder:\n{folder}\n\nUse it anyway?"):
            return
        self.app.save_settings()            # zapis do dotychczasowego folderu, zanim go zmienimy
        try:
            lmu_paths.choose(folder)
            subprocess.Popen([sys.executable, *(a for a in sys.argv[1:] if not a.startswith("--update"))])
        except OSError as e:
            messagebox.showerror("Recordings", f"Could not change the folder.\n\n{e}")
            return
        self.app.voice.stop()
        self.app.root.destroy()
