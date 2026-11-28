import base64
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import URLError
from ascensore import Ascensore
from porta_pinpad import PinPad

import requests

BASE_DIR = Path(__file__).resolve().parent


class FlowStopped(Exception):
    """Il flusso è stato interrotto dall'utente (Stop)."""


class FlowControl:
    """Controllo di un flusso in esecuzione: pausa (tra uno step e l'altro) e stop."""

    def __init__(self):
        self._stop = threading.Event()
        self._run = threading.Event()
        self._run.set()

    @property
    def stopped(self):
        return self._stop.is_set()

    @property
    def paused(self):
        return not self._run.is_set()

    def pause(self):
        self._run.clear()

    def resume(self):
        self._run.set()

    def stop(self):
        self._stop.set()
        self._run.set()  # sblocca un'eventuale pausa

    def check(self):
        if self._stop.is_set():
            raise FlowStopped()

    def wait_if_paused(self, on_pause=None, on_resume=None):
        """Blocca finché in pausa; solleva FlowStopped se arriva lo stop."""
        if self.paused:
            if on_pause:
                on_pause()
            while self.paused and not self.stopped:
                self._run.wait(0.2)
            if on_resume and not self.stopped:
                on_resume()
        self.check()


def load_env(path=BASE_DIR / ".env"):
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_env()
BASE_URL = os.environ["ZCS_BASE_URL"]

# Sessione ZCS: access_token, organization_id, customer_id e scadenza
session = {}


RETRY_DELAY = 5      # secondi tra un tentativo e l'altro
RETRY_MAX_WAIT = 300  # oltre questo tempo senza connessione si rinuncia


def zcs_post(*args, control=None, **kwargs):
    """requests.post che ritenta se il server ZCS non è raggiungibile (DNS, rete, connessione
    rifiutata). Ritenta solo errori di connessione, quando la richiesta non è arrivata al
    server: timeout in lettura ed errori HTTP non vengono ripetuti. Interrompibile con Stop."""
    inizio = time.time()
    n = 0
    while True:
        n += 1
        try:
            return requests.post(*args, **kwargs)
        except requests.ConnectionError as exc:
            if time.time() - inizio + RETRY_DELAY > RETRY_MAX_WAIT:
                raise
            print(f"Server ZCS non raggiungibile (tentativo {n}): {type(exc).__name__}; "
                  f"riprovo tra {RETRY_DELAY}s")
            if control:
                if control._stop.wait(RETRY_DELAY):
                    control.check()
            else:
                time.sleep(RETRY_DELAY)


def login(control=None):
    resp = zcs_post(
        f"{BASE_URL}/v1/user/login",
        auth=(os.environ["ZCS_USERNAME"], os.environ["ZCS_PASSWORD"]),
        timeout=15,
        control=control,
    )
    body = resp.json()
    if not body.get("success"):
        raise RuntimeError(f"Login fallito ({resp.status_code}): {body}")
    data = body["data"]
    session.update(
        access_token=data["access_token"],
        organization_id=data["organization_id"],
        customer_id=data.get("customer_id"),
        expires_at=time.time() + data["expires_in"],
    )
    return session


def auth_headers(control=None):
    # rinnova il token con 60 s di margine sulla scadenza (3600 s)
    if not session or time.time() > session["expires_at"] - 60:
        login(control)
    return {"Authorization": f"Bearer {session['access_token']}"}


def run_task(step, control=None):
    """Accoda su ZCS uno step di tipo 'task': {"type": "task", "name": ..., "to": {"id": ...}}."""
    payload = {
        "user": "pietro",
        "priority": 10,
        "points": [{"id": step["to"]["id"], "delay": 1}],
        #"trays": [{"delay": 1, "index": 1, "point": step["to"]["id"], "type": step["name"]}],
        "taskBitmask": 0,
    }
    resp = zcs_post(
        f"{BASE_URL}/v1/robot/tasks",
        params={"bt_address": os.environ["ROBOT_BT_ADDRESS"]},
        headers=auth_headers(control),
        json=payload,
        timeout=15,
        control=control,
    )
    body = resp.json()
    if not body.get("success"):
        raise RuntimeError(f"Accodamento task fallito ({resp.status_code}): {body}")
    return body


TASK_TIMEOUT = 255


def monitor_task(point, timeout=600, host="0.0.0.0", port=80, control=None):
    """Ascolta i webhook navigationState (Pub/Sub push su /webhook) e ritorna `point`
    quando il robot vi è arrivato (statusCode ARRIVED_AT_DESTINATION).

    Il monitoraggio parte solo dopo un evento con currentNavigationTask in stato RUNNING
    verso `point`, così un ARRIVED_AT_DESTINATION residuo del viaggio precedente è ignorato.
    Il punto raggiunto si legge da destinationId o, se è 0, da currentPoint.
    Ritorna 255 se il robot non arriva entro `timeout` secondi.
    La porta 80 richiede root ed è quella su cui arriva il tunnel autossh.
    """
    avviato = []
    arrivato = []

    class NavigationStateHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path != "/webhook":
                self.send_response(404)
                self.end_headers()
                return
            # 204 sempre, altrimenti Pub/Sub ritenta la consegna
            self.send_response(204)
            self.end_headers()

            try:
                message = json.loads(body)["message"]
                payload = json.loads(base64.b64decode(message["data"]))
            except (ValueError, KeyError, TypeError):
                return
            if message.get("attributes", {}).get("node_name") != "navigationState":
                return

            nav = payload.get("node", {}).get("value", {})
            cur_task = payload.get("currentNavigationTask", {})
            cur_point = cur_task.get("currentPoint")
            status = nav.get("statusCode")
            dest = nav.get("destinationId")

            if not avviato:
                if cur_task.get("currentState") != "RUNNING" or cur_point != point:
                    print(f"In attesa del task verso {point}: ignoro Status: {status}  point={cur_point}")
                    return
                print(f"Task {cur_task.get('currentTaskId')} RUNNING verso {point}: inizio monitoraggio")
                avviato.append(True)

            print(
                f"Status: {status}  dest={dest}  point={cur_point}  "
                f"rimanente={nav.get('remainingLengthEstimate')} m / {nav.get('remainingTimeEstimate')} s"
            )
            if nav.get("waitingConfirmation", {}).get("robot"):
                print("  robot in attesa di conferma")
            if status == "ARRIVED_AT_DESTINATION" and point in (dest, cur_point):
                arrivato.append(True)

    with HTTPServer((host, port), NavigationStateHandler) as server:
        fine = time.monotonic() + timeout
        while not arrivato:
            if control:
                control.check()
            restante = fine - time.monotonic()
            if restante <= 0:
                return TASK_TIMEOUT
            server.timeout = min(restante, 0.5)  # slice corti: lo stop è reattivo
            server.handle_request()
    return point


ASCENSORE_TIMEOUT = 255


def chiama_ascensore(piano, ascensore=None, timeout=60, poll_interval=1.0):
    """Chiama l'ascensore al piano e ritorna il piano solo quando è arrivato.

    Ritorna 255 se la chiamata non è accettata o l'ascensore non arriva entro `timeout` secondi.
    """
    ascensore = ascensore or Ascensore()
    piano_int = ascensore._normalizza_piano(piano)
    if piano_int is None:
        return ASCENSORE_TIMEOUT

    inizio = time.monotonic()
    try:
        if not ascensore.post_chiama(piano).accettata:
            return ASCENSORE_TIMEOUT
    except (URLError, ValueError):
        return ASCENSORE_TIMEOUT

    while time.monotonic() - inizio < timeout:
        try:
            stato = ascensore.get_stato()
            if stato.piano == piano_int and not stato.in_movimento:
                return piano_int
        except (URLError, ValueError):
            pass  # errore transitorio: riprova fino al timeout
        time.sleep(poll_interval)
    return ASCENSORE_TIMEOUT


def roarm_script(step):
    """Percorso dello script di uno step "muovi_roarm": "filename" relativo alla
    cartella ROARM_DIR del .env (default ../RoArm-M2-S/source), oppure assoluto."""
    roarm_dir = os.environ.get("ROARM_DIR", "../RoArm-M2-S/source")
    script = (BASE_DIR / roarm_dir / step["filename"]).resolve()
    if not script.is_file():
        raise ValueError(f"Script RoArm non trovato: {script}")
    return script


def muovi_roarm(step, timeout=300, control=None):
    """Esegue lo script Python di uno step "muovi_roarm" e ritorna True se termina
    con codice di uscita 0. Usa il venv accanto allo script (venv/bin/python) se c'è.
    Lo stop dell'utente termina il processo."""
    script = roarm_script(step)
    venv_python = script.parent / "venv" / "bin" / "python"
    python = str(venv_python) if venv_python.exists() else sys.executable
    print(f"RoArm: eseguo {script}", flush=True)
    # -u: output non bufferizzato, così il log scorre in tempo reale
    proc = subprocess.Popen(
        [python, "-u", script.name], cwd=script.parent,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    threading.Thread(
        target=lambda: [print(f"  [roarm] {riga.rstrip()}", flush=True) for riga in proc.stdout],
        daemon=True,
    ).start()
    fine = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if control:
                control.check()
            if time.monotonic() > fine:
                raise subprocess.TimeoutExpired(str(script), timeout)
            time.sleep(0.2)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    print(f"RoArm: {script.name} terminato con codice {proc.returncode}")
    return proc.returncode == 0


STEP_TYPES = ("task", "api_ascensore", "api_pinpad", "muovi_roarm")


def orchestratore_manager(flow_file=None, task_timeout=600, control=None, on_event=None):
    """Esegue uno per uno gli steps del flusso robotico (default: FLOW_FILE nel .env).

      task           run_task(step), poi monitor_task(step["to"]["id"]) fino all'arrivo
      api_ascensore  Ascensore.ascensore_manager(step)
      api_pinpad     PinPad.pinpad_manager(step)
      muovi_roarm    muovi_roarm(step): esegue lo script "filename", ok se esce con codice 0

    Si ferma al primo step fallito. Ritorna True se tutti gli steps sono completati.

    Opzionali (usati dalla GUI):
      control   FlowControl: pausa tra uno step e l'altro, stop immediato per task/roarm
                (api_ascensore e api_pinpad non sono interrompibili: lo stop vale a fine step)
      on_event  callback(dict) con "event" in: flow_start, step_start, step_end, paused,
                resumed, flow_end (con "result": completed | failed | stopped)
    """
    def emit(event, **dati):
        if on_event:
            on_event({"event": event, **dati})

    flow = json.loads(Path(flow_file or BASE_DIR / os.environ["FLOW_FILE"]).read_text())
    steps = flow["steps"]
    for i, step in enumerate(steps, 1):
        if step.get("type") not in STEP_TYPES:
            raise ValueError(f"Step {i}: type non supportato: {step.get('type')!r}")
        if step["type"] == "muovi_roarm":
            roarm_script(step)

    emit("flow_start", total=len(steps))
    for i, step in enumerate(steps, 1):
        try:
            if control:
                control.wait_if_paused(
                    on_pause=lambda: (print("== In pausa"), emit("paused", index=i)),
                    on_resume=lambda: (print("== Ripreso"), emit("resumed", index=i)),
                )
            print(f"== Step {i}/{len(steps)}: {step['type']} {step.get('name', '')}")
            emit("step_start", index=i, total=len(steps), type=step["type"],
                 name=step.get("name", ""))
            if step["type"] == "task":
                run_task(step, control=control)
                point = step["to"]["id"]
                ok = monitor_task(point, timeout=task_timeout, control=control) == point
            elif step["type"] == "api_ascensore":
                ok = Ascensore.ascensore_manager(step) != Ascensore.PIANO_NON_RAGGIUNTO
            elif step["type"] == "api_pinpad":
                ok = PinPad.pinpad_manager(step)
            else:
                ok = muovi_roarm(step, control=control)
            if control:
                control.check()
        except FlowStopped:
            print(f"Step {i} interrotto dall'utente: flusso fermato")
            emit("step_end", index=i, ok=False)
            emit("flow_end", result="stopped")
            return False
        except (RuntimeError, ValueError, KeyError, OSError, requests.RequestException,
                subprocess.SubprocessError) as exc:
            print(f"Step {i} in errore: {exc}")
            ok = False
        emit("step_end", index=i, ok=ok)
        if not ok:
            print(f"Step {i} fallito: flusso interrotto")
            emit("flow_end", result="failed")
            return False
    print("Flusso completato")
    emit("flow_end", result="completed")
    return True


if __name__ == "__main__":
    orchestratore_manager()