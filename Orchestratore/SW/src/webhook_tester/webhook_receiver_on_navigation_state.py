"""
webhook_receiver.py
Server HTTP che riceve eventi Pub/Sub push dal sistema Amico Robot.
Avvialo con: sudo python webhook_receiver.py   (porta 80 richiede root)
Ascolta su http://localhost:80/webhook
Esposto pubblicamente su https://robotready.duckdns.org/webhook
"""

import json
import base64
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import datetime, timezone

# ─── Configurazione ───────────────────────────────────────────────────────────
HOST = "0.0.0.0"
PORT = 80   # tunnel: autossh -R 8080:localhost:80 → nginx sul VPS porta 443→8080
VERIFY_OIDC = False   # Metti True in produzione (richiede google-auth installata)
ORG_ID      = "IL-TUO-ORGANIZATION-ID"   # es. "4EFF3F15-08E1-4582-A4B8-2188206349E4"
# ──────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger(__name__)


# ── Verifica OIDC opzionale ───────────────────────────────────────────────────

def verify_oidc_token(auth_header: str) -> bool:
    """
    Verifica il token OIDC firmato da Google.
    Richiede: pip install google-auth
    """
    try:
        from google.oauth2 import id_token
        from google.auth.transport import requests as google_requests
    except ImportError:
        log.warning("google-auth non installata — verifica OIDC saltata. "
                    "Installa con: pip install google-auth")
        return True

    if not auth_header.startswith("Bearer "):
        log.warning("Header Authorization assente o malformato")
        return False

    token = auth_header.split("Bearer ")[1]
    expected_audience = f"amico-org-{ORG_ID}"
    expected_sa = "pubsub-push-oidc@amico-on-cloud.iam.gserviceaccount.com"

    try:
        claims = id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
            audience=expected_audience,
        )
    except ValueError as e:
        log.warning(f"Token OIDC non valido: {e}")
        return False

    if claims.get("email") != expected_sa:
        log.warning(f"Service account inatteso: {claims.get('email')}")
        return False

    return True


# ── Decodifica messaggio Pub/Sub ──────────────────────────────────────────────

def decode_pubsub_message(body: dict) -> dict | None:
    """
    Estrae e decodifica il payload da un messaggio Pub/Sub push.
    Il campo message.data è una stringa base64 che contiene il JSON del robot.
    """
    try:
        message = body.get("message", {})
        data_b64 = message.get("data", "")
        if not data_b64:
            log.warning("Campo message.data assente o vuoto")
            return None

        data_bytes = base64.b64decode(data_b64)
        payload = json.loads(data_bytes.decode("utf-8"))
        return payload
    except Exception as e:
        log.error(f"Errore decodifica payload: {e}")
        return None


# ── Handler degli eventi ──────────────────────────────────────────────────────

def handle_all_robot_event(payload: dict, attributes: dict):
    """
    Gestisce l'evento 'all_robot' (snapshot completo del robot).
    Modifica questa funzione con la tua logica applicativa.
    """
    bt_address = payload.get("bt_address") or attributes.get("bt_address", "?")
    topic = payload.get("topic") or attributes.get("topic", "?")

    log.info(f"── Evento ricevuto ────────────────────────────────")
    log.info(f"  Robot    : {bt_address}")
    log.info(f"  Topic    : {topic}")
    log.info(f"  Timestamp: {payload.get('timestamp', 'n/a')}")

    # Stato batteria
    charge = payload.get("chargeState", {})
    log.info(f"  Batteria : {charge.get('chargeAmount')}% — {charge.get('statusCode')}")

    # Stato motori
    motors = payload.get("motorsState", {})
    log.info(f"  Motori   : {motors.get('statusDescription')} (code {motors.get('statusCode')})")
    if motors.get("emergencyButtonActivated"):
        log.warning("  ⚠  EMERGENZA FISICA ATTIVA")
    if motors.get("emergencyRemoteActivated"):
        log.warning("  ⚠  EMERGENZA REMOTA ATTIVA")

    # Navigazione
    nav = payload.get("navigationState", {})
    log.info(f"  Naviga   : {nav.get('statusCode')} — dest={nav.get('destinationId')}")

    # Posizione
    pos = payload.get("positionState", {})
    log.info(f"  Posizione: x={pos.get('x')}, y={pos.get('y')}, rot={pos.get('rotation')}")

    # Task in corso
    log.info(f"  Task     : {'in corso' if payload.get('isDoingTask') else 'nessuno'}")

    log.info(f"───────────────────────────────────────────────────")

    # ── Aggiungi qui la tua logica ────────────────────────────────────────────
    # es. salva su DB, invia notifica push, aggiorna dashboard, ecc.


def handle_navigation_state_event(payload: dict, attributes: dict):
    """
    Gestisce gli eventi di aggiornamento navigationState.
    Struttura reale: payload contiene bt_address, changed_path, node{name,value},
    currentNavigationTask, lastTaskOutcome.
    """
    bt_address = payload.get("bt_address") or attributes.get("bt_address", "?")
    node       = payload.get("node", {})
    nav        = node.get("value", {})
    cur_task   = payload.get("currentNavigationTask", {})
    last_out   = payload.get("lastTaskOutcome", {})

    status_code  = nav.get("statusCode", "?")
    dest_id      = nav.get("destinationId", 0)
    rem_len      = nav.get("remainingLengthEstimate", -1)
    rem_time     = nav.get("remainingTimeEstimate", -1)
    tot_len      = nav.get("totalLengthEstimate", -1)
    tot_time     = nav.get("totalTimeEstimate", -1)
    wait_api     = nav.get("waitingConfirmation", {}).get("api", False)
    wait_robot   = nav.get("waitingConfirmation", {}).get("robot", False)

    cur_point    = cur_task.get("currentPoint", "?")
    cur_state    = cur_task.get("currentState", "?")
    cur_task_id  = cur_task.get("currentTaskId", "?")
    next_points  = cur_task.get("nextPointIds", [])

    last_outcome = last_out.get("outcome", "?")
    last_point   = last_out.get("pointId", "?")
    last_task_id = last_out.get("taskId", "?")

    log.info(f"── navigationState ────────────────────────────────")
    log.info(f"  Robot       : {bt_address}")
    log.info(f"  Status      : {status_code}  dest={dest_id}")

    if status_code == "RUNNING":
        log.info(f"  Rimanente   : {rem_len:.6g} m  /  {rem_time:.6g} s")
        log.info(f"  Totale      : {tot_len:.6g} m  /  {tot_time:.6g} s")
    else:
        log.info(f"  rem_length  : {rem_len}    rem_time: {rem_time}")
        log.info(f"  tot_length  : {tot_len}    tot_time: {tot_time}")

    log.info(f"  Wait API    : {wait_api}    Wait Robot: {wait_robot}")

    if wait_robot:
        log.warning("  ⚠  ROBOT IN ATTESA DI CONFERMA")

    log.info(f"  CurTask     : id={cur_task_id}  state={cur_state}  point={cur_point}  next={next_points}")
    log.info(f"  LastOutcome : {last_outcome}  point={last_point}  task={last_task_id}")
    log.info(f"───────────────────────────────────────────────────")

    # ── Aggiungi qui la tua logica ────────────────────────────────────────────
    # es. aggiorna stato navigazione su DB, notifica arrivato a destinazione, ecc.


# ── Router per eventi node-change ─────────────────────────────────────────────

NODE_HANDLERS = {
    "navigationState": handle_navigation_state_event,
    # "positionState":   handle_position_state_event,   # aggiungi altri nodi
    # "chargeState":     handle_charge_state_event,
}


EVENT_HANDLERS = {
    "all_robot": handle_all_robot_event,
    # "emergency_button_status": handle_emergency_event,  # aggiungi altri topic
}


# ── HTTP Handler ──────────────────────────────────────────────────────────────

class WebhookHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass  # Silenzio il log di default (usiamo il nostro)

    def do_POST(self):
        if self.path != "/webhook":
            self._respond(404, "Not found")
            return

        # Verifica OIDC (solo in produzione)
        if VERIFY_OIDC:
            auth = self.headers.get("Authorization", "")
            if not verify_oidc_token(auth):
                self._respond(401, "Unauthorized")
                return

        # Leggi body
        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length)

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            log.error("Body non è JSON valido")
            self._respond(400, "Bad Request")
            return

        # Decodifica messaggio Pub/Sub
        payload = decode_pubsub_message(body)
        if payload is None:
            self._respond(400, "Bad Request")
            return

        # Identifica il tipo di evento e instrada all'handler corretto
        message    = body.get("message", {})
        attributes = message.get("attributes", {})

        # Gli eventi node-change (es. navigationState) usano node_name negli attributi
        # e non hanno un campo topic nel payload.
        node_name = attributes.get("node_name")
        if node_name:
            handler = NODE_HANDLERS.get(node_name)
            if handler:
                handler(payload, attributes)
            else:
                log.info(f"Evento node-change non gestito: node_name='{node_name}'")
                log.debug(f"Payload completo:\n{json.dumps(payload, indent=2)}")
            # Fine: evento node-change consegnato
        else:
            # Evento classico con topic (es. all_robot)
            topic = payload.get("topic") or attributes.get("topic", "unknown")
            handler = EVENT_HANDLERS.get(topic)
            if handler:
                handler(payload, attributes)
            else:
                log.info(f"Evento ricevuto su topic non gestito: '{topic}'")
                log.debug(f"Payload completo:\n{json.dumps(payload, indent=2)}")

        # Risponde 204 — Pub/Sub considera il messaggio consegnato
        self._respond(204, "")

    def _respond(self, code: int, body: str):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        if body:
            self.wfile.write(body.encode())


# ── Avvio server ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    server = HTTPServer((HOST, PORT), WebhookHandler)
    log.info(f"Receiver in ascolto su http://{HOST}:{PORT}/webhook")
    log.info("Premi Ctrl+C per fermare.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Server fermato.")
