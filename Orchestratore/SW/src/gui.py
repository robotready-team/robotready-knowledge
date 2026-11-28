"""GUI CustomTkinter per l'orchestratore: carica un flusso JSON, Start / Pausa / Stop, log in tempo reale.

La GUI non apre server né porte: usa solo orchestratore_manager() (che per i task ascolta
i webhook sulla porta già configurata, come da riga di comando).

Dipendenze: customtkinter, pillow (vedi .venv).
"""

import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

import orchestratore as orc

POLL_MS = 100
LOGO = Path(__file__).resolve().parent / "assets" / "logo.png"

# Palette dal logo
NAVY = "#1c2b6c"
NAVY_HOVER = "#2a3d8f"
BLUE = "#1e98e3"
BLUE_HOVER = "#157fc2"
BG = "#ffffff"
CARD = "#f1f5fb"
BORDER = "#d5deee"
MUTED = "#6b7794"
OK = "#1f9d55"
KO = "#d64545"
WARN = "#e08a00"
LOG_BG = "#0e1740"
LOG_FG = "#d6e4ff"

ctk.set_appearance_mode("light")


class QueueWriter:
    """Sostituisce sys.stdout/stderr: ogni riga stampata finisce nella coda del log."""

    def __init__(self, q, originale):
        self.q = q
        self.originale = originale
        self._buf = ""

    def write(self, testo):
        if self.originale:
            self.originale.write(testo)
        self._buf += testo
        while "\n" in self._buf:
            riga, self._buf = self._buf.split("\n", 1)
            self.q.put(("log", riga))
        return len(testo)

    def flush(self):
        if self.originale:
            self.originale.flush()


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("Orchestratore robot")
        self.geometry("900x760")
        self.minsize(700, 600)

        self.q = queue.Queue()
        self.flow_path = None
        self.total = 0
        self.control = None
        self.worker = None
        self.cards = {}

        sys.stdout = QueueWriter(self.q, sys.__stdout__)
        sys.stderr = QueueWriter(self.q, sys.__stderr__)

        self._build()
        self._set_state("idle")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(POLL_MS, self._poll)

    # ------------------------------------------------------------------ UI
    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=2)
        self.grid_rowconfigure(3, weight=3)

        # Header: logo + titolo + file caricato
        header = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 8))
        header.grid_columnconfigure(1, weight=1)
        try:
            img = Image.open(LOGO)
            self._icona = tk.PhotoImage(file=str(LOGO)).subsample(8)  # 1040 px -> 130 px
            self.iconphoto(True, self._icona)
            logo = ctk.CTkImage(light_image=img, size=(64, 64))
            ctk.CTkLabel(header, image=logo, text="").grid(row=0, column=0, rowspan=2,
                                                           padx=(0, 12))
        except OSError:
            pass
        ctk.CTkLabel(header, text="Orchestratore robot", text_color=NAVY, anchor="w",
                     font=ctk.CTkFont(size=24, weight="bold")).grid(row=0, column=1, sticky="sw")
        self.lbl_file = ctk.CTkLabel(header, text="Nessun flusso caricato", text_color=MUTED,
                                     anchor="w")
        self.lbl_file.grid(row=1, column=1, sticky="nw")

        # Barra comandi
        barra = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        barra.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 8))
        self.btn_carica = ctk.CTkButton(
            barra, text="📂  Carica JSON", command=self._carica, width=150, height=38,
            fg_color=BG, text_color=NAVY, border_width=2, border_color=NAVY,
            hover_color=CARD)
        self.btn_start = ctk.CTkButton(
            barra, text="▶  Start", command=self._start, width=120, height=38,
            fg_color=BLUE, hover_color=BLUE_HOVER)
        self.btn_pausa = ctk.CTkButton(
            barra, text="⏸  Pausa", command=self._pausa, width=130, height=38,
            fg_color=NAVY, hover_color=NAVY_HOVER)
        self.btn_stop = ctk.CTkButton(
            barra, text="⏹  Stop", command=self._stop, width=110, height=38,
            fg_color=KO, hover_color="#b53232")
        for b in (self.btn_carica, self.btn_start, self.btn_pausa, self.btn_stop):
            b.pack(side="left", padx=(0, 10))
            b.configure(font=ctk.CTkFont(size=14, weight="bold"))
        self.var_loop = tk.BooleanVar(value=False)
        self.chk_loop = ctk.CTkCheckBox(barra, text="Ripeti in loop", variable=self.var_loop,
                                        text_color=NAVY, fg_color=BLUE, hover_color=BLUE_HOVER)
        self.chk_loop.pack(side="left", padx=(6, 10))
        self.lbl_giri = ctk.CTkLabel(barra, text="", text_color=NAVY,
                                     font=ctk.CTkFont(size=14, weight="bold"))
        self.lbl_giri.pack(side="left")

        # Elenco step come card
        self.steps_frame = ctk.CTkScrollableFrame(
            self, fg_color=BG, border_width=1, border_color=BORDER, corner_radius=12,
            label_text="Flusso", label_text_color="white", label_fg_color=NAVY,
            label_font=ctk.CTkFont(size=13, weight="bold"))
        self.steps_frame.grid(row=2, column=0, sticky="nsew", padx=20, pady=(0, 10))
        self.steps_frame.grid_columnconfigure(0, weight=1)

        # Riquadro esecuzione: step corrente + log
        box = ctk.CTkFrame(self, fg_color=CARD, border_width=2, border_color=NAVY,
                           corner_radius=14)
        box.grid(row=3, column=0, sticky="nsew", padx=20, pady=(0, 18))
        box.grid_columnconfigure(1, weight=1)
        box.grid_rowconfigure(3, weight=1)

        self.lbl_step = ctk.CTkLabel(box, text="—", text_color=NAVY, anchor="w",
                                     font=ctk.CTkFont(size=40, weight="bold"))
        self.lbl_step.grid(row=0, column=0, rowspan=2, sticky="w", padx=(18, 18), pady=(10, 0))
        self.lbl_nome = ctk.CTkLabel(box, text="", text_color=NAVY, anchor="w",
                                     font=ctk.CTkFont(size=18, weight="bold"))
        self.lbl_nome.grid(row=0, column=1, sticky="sew", padx=(0, 18), pady=(12, 0))
        self.lbl_stato = ctk.CTkLabel(box, text="Pronto", text_color=MUTED, anchor="w")
        self.lbl_stato.grid(row=1, column=1, sticky="new", padx=(0, 18))

        self.progress = ctk.CTkProgressBar(box, progress_color=BLUE, fg_color=BORDER, height=10)
        self.progress.set(0)
        self.progress.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18, pady=(8, 10))

        self.log = ctk.CTkTextbox(box, fg_color=LOG_BG, text_color=LOG_FG, corner_radius=10,
                                  font=ctk.CTkFont(family="monospace", size=12), wrap="none")
        self.log.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=14, pady=(0, 14))
        self.log.configure(state="disabled")

    def _set_state(self, stato):
        """idle | running | pausing | paused | stopping"""
        self.ui_state = stato
        run = stato in ("running", "pausing", "paused", "stopping")
        attivo = stato in ("running", "pausing", "paused")

        def abilita(btn, si):
            btn.configure(state="normal" if si else "disabled")

        abilita(self.btn_carica, not run)
        abilita(self.chk_loop, not run)
        abilita(self.btn_start, bool(self.flow_path) and not run)
        abilita(self.btn_pausa, attivo)
        abilita(self.btn_stop, attivo)
        self.btn_pausa.configure(
            text="▶  Riprendi" if stato in ("paused", "pausing") else "⏸  Pausa")

    def _stato(self, testo, colore=MUTED):
        self.lbl_stato.configure(text=testo, text_color=colore)

    # ---------------------------------------------------------------- card
    def _svuota_cards(self):
        for c in self.cards.values():
            c["frame"].destroy()
        self.cards = {}

    def _crea_card(self, i, step):
        f = ctk.CTkFrame(self.steps_frame, fg_color=CARD, corner_radius=10, border_width=2,
                         border_color=CARD)
        f.grid(row=i - 1, column=0, sticky="ew", padx=6, pady=3)
        f.grid_columnconfigure(2, weight=1)
        badge = ctk.CTkLabel(f, text=str(i), width=30, height=30, corner_radius=15,
                             fg_color=NAVY, text_color="white",
                             font=ctk.CTkFont(weight="bold"))
        badge.grid(row=0, column=0, padx=(10, 10), pady=8)
        ctk.CTkLabel(f, text=step["type"], text_color=BLUE, width=110, anchor="w",
                     font=ctk.CTkFont(weight="bold")).grid(row=0, column=1)
        ctk.CTkLabel(f, text=step.get("name", "") or "—", text_color=NAVY,
                     anchor="w").grid(row=0, column=2, sticky="ew", padx=6)
        esito = ctk.CTkLabel(f, text="", width=120, anchor="e", text_color=MUTED,
                             font=ctk.CTkFont(weight="bold"))
        esito.grid(row=0, column=3, padx=(6, 12))
        self.cards[i] = {"frame": f, "badge": badge, "esito": esito}

    def _card_stato(self, i, testo, colore, bordo=None, badge=None):
        c = self.cards.get(i)
        if not c:
            return
        c["esito"].configure(text=testo, text_color=colore)
        c["frame"].configure(border_color=bordo or CARD)
        if badge:
            c["badge"].configure(fg_color=badge)

    # ------------------------------------------------------------- azioni
    def _carica(self):
        path = filedialog.askopenfilename(
            title="Carica flusso", filetypes=[("JSON", "*.json"), ("Tutti i file", "*.*")],
            initialdir=str(orc.BASE_DIR))
        if not path:
            return
        try:
            steps = json.loads(Path(path).read_text())["steps"]
            for i, s in enumerate(steps, 1):
                if s.get("type") not in orc.STEP_TYPES:
                    raise ValueError(f"Step {i}: type non supportato: {s.get('type')!r}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Flusso non valido", f"{path}\n\n{exc}")
            return
        self.flow_path = path
        self.total = len(steps)
        self.lbl_file.configure(text=Path(path).name, text_color=BLUE)
        self._svuota_cards()
        for i, s in enumerate(steps, 1):
            self._crea_card(i, s)
        self.lbl_step.configure(text=f"0/{self.total}")
        self.lbl_nome.configure(text="")
        self._stato("Pronto")
        self.progress.set(0)
        self._log_line(f"== Flusso caricato: {path} ({self.total} step)")
        self._set_state("idle")

    def _start(self):
        if not self.flow_path or (self.worker and self.worker.is_alive()):
            return
        self.control = orc.FlowControl()
        for i in self.cards:
            self._card_stato(i, "", MUTED, badge=NAVY)
        self.progress.set(0)
        loop = self.var_loop.get()
        self.lbl_giri.configure(text="Esecuzioni: 0" if loop else "")
        self.worker = threading.Thread(target=self._run,
                                       args=(self.flow_path, self.control, loop), daemon=True)
        self._set_state("running")
        self.worker.start()

    def _run(self, path, control, loop=False):
        def on_event(e):
            # in loop il "completed" di un giro non chiude il flusso: lo gestisce il ciclo
            if loop and e["event"] == "flow_end" and e["result"] == "completed":
                return
            self.q.put(("evt", e))

        try:
            giri = 0
            while True:
                if orc.orchestratore_manager(flow_file=path, control=control,
                                             on_event=on_event):
                    giri += 1
                    if not loop:
                        break
                    print(f"== Esecuzione {giri} completata")
                    self.q.put(("evt", {"event": "loop_iter", "count": giri}))
                    if control.stopped:
                        self.q.put(("evt", {"event": "flow_end", "result": "stopped"}))
                        break
                else:  # fallito o fermato: flow_end già emesso dal manager
                    if loop:
                        print(f"== Loop interrotto dopo {giri} esecuzioni complete")
                    break
        except Exception as exc:  # errore imprevisto: lo mostriamo e sblocchiamo la GUI
            self.q.put(("log", f"ERRORE: {type(exc).__name__}: {exc}"))
            self.q.put(("evt", {"event": "flow_end", "result": "failed"}))

    def _pausa(self):
        if not self.control:
            return
        if self.control.paused:
            self.control.resume()
            self._set_state("running")
            self._stato("In esecuzione…", OK)
        else:
            self.control.pause()
            self._set_state("pausing")
            self._stato("Pausa richiesta: lo step in corso finisce, poi si ferma…", WARN)

    def _stop(self):
        if not self.control:
            return
        self.control.stop()
        self._set_state("stopping")
        self._stato("Stop in corso…", KO)

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Esci", "Flusso in esecuzione: fermarlo e uscire?"):
                return
            self.control.stop()
            self.worker.join(timeout=3)
        self.destroy()

    # ------------------------------------------------------- coda eventi/log
    def _log_line(self, riga):
        self.log.configure(state="normal")
        self.log.insert("end", riga + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 5000:  # limita la memoria
            self.log.delete("1.0", "1000.0")
        self.log.configure(state="disabled")
        self.log.see("end")

    def _poll(self):
        try:
            while True:
                tipo, dato = self.q.get_nowait()
                if tipo == "log":
                    self._log_line(dato)
                else:
                    self._evento(dato)
        except queue.Empty:
            pass
        self.after(POLL_MS, self._poll)

    def _evento(self, e):
        ev = e["event"]
        if ev == "step_start":
            i = e["index"]
            self.lbl_step.configure(text=f"{i}/{e['total']}")
            self.lbl_nome.configure(text=f"{e['type']}  {e['name']}".strip())
            if self.ui_state == "running":
                self._stato("In esecuzione…", OK)
            self._card_stato(i, "⏳ in corso", BLUE, bordo=BLUE, badge=BLUE)
        elif ev == "step_end":
            i = e["index"]
            if e["ok"]:
                self._card_stato(i, "✔ OK", OK, badge=OK)
                self.progress.set(i / max(self.total, 1))
            else:
                self._card_stato(i, "✖ FALLITO", KO, bordo=KO, badge=KO)
        elif ev == "loop_iter":
            self.lbl_giri.configure(text=f"Esecuzioni: {e['count']}")
            for i in self.cards:
                self._card_stato(i, "", MUTED, badge=NAVY)
            self.progress.set(0)
        elif ev == "paused":
            self._set_state("paused")
            self._stato("IN PAUSA (premi Riprendi)", WARN)
        elif ev == "resumed":
            self._set_state("running")
            self._stato("In esecuzione…", OK)
        elif ev == "flow_end":
            testo, colore = {
                "completed": ("Flusso completato", OK),
                "failed": ("Flusso FALLITO", KO),
                "stopped": ("Flusso fermato dall'utente", WARN),
            }[e["result"]]
            self._stato(testo, colore)
            self._set_state("idle")


if __name__ == "__main__":
    App().mainloop()
