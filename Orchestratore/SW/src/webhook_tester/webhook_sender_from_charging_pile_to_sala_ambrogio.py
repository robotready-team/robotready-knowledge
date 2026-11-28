"""
webhook_sender.py
Simula la sequenza di eventi reali Pub/Sub push verso il tuo endpoint webhook locale.
Riproduce esattamente il log: spostamento da charging pile → sala ambrogio
con aggiornamenti navigationState ogni secondo, terminando con ARRIVED_AT_DESTINATION.

Avvio: python3 webhook_sender.py
"""

import json
import base64
import time
import requests
from datetime import datetime, timezone

# ─── Configurazione ───────────────────────────────────────────────────────────
WEBHOOK_URL  = "https://robotready.duckdns.org/webhook"
BT_ADDRESS   = "60:FB:00:91:0E:6A"
TASK_ID      = "KkzGzKm7VHVTIG0WKhRq"
POINT_ID     = 154
SUBSCRIPTION = "projects/amico-on-cloud/subscriptions/simulated-sub"

LAST_TASK_OUTCOME = {
    "outcome": "COMPLETED",
    "pointId": 187,
    "taskId": "sAjanmaHB7AJ2ZrtdZt6",
    "timestamp": 1793255806995,
}

# Sequenza di (remainingLength, remainingTime, totalLength, totalTime) estratta dal log.
# L'ultimo elemento usa statusCode ARRIVED_AT_DESTINATION.
NAV_STEPS = [
    # (remainingLength, remainingTime, totalLength, totalTime, statusCode, destinationId)
    # ── Primo evento: distanze negative (avvio task) ──
    (-1,          -2.5,         -1,        -2.5,        "RUNNING",                   0),
    # ── Percorso in corso ────────────────────────────────────────────────────
    (8.373034,    20.932583,    8.376793,  20.941982,   "RUNNING",                   0),
    (8.431216,    21.078041,    8.597803,  21.494507,   "RUNNING",                   0),
    (8.020336,    20.050840,    8.597803,  21.494507,   "RUNNING",                   0),
    (7.403638,    18.509096,    8.597803,  21.494507,   "RUNNING",                   0),
    (6.636184,    16.590460,    8.597803,  21.494507,   "RUNNING",                   0),
    (5.852613,    14.631534,    8.597803,  21.494507,   "RUNNING",                   0),
    (6.196012,    15.490030,    8.597803,  21.494507,   "RUNNING",                   0),
    (5.442417,    13.606043,    8.597803,  21.494507,   "RUNNING",                   0),
    (4.701545,    11.753863,    8.597803,  21.494507,   "RUNNING",                   0),
    (3.791361,     9.478403,    8.597803,  21.494507,   "RUNNING",                   0),
    (3.029741,     7.574351,    8.597803,  21.494507,   "RUNNING",                   0),
    (2.170152,     5.425379,    8.597803,  21.494507,   "RUNNING",                   0),
    (1.332873,     3.332183,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.703855,     1.759637,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.347136,     0.867840,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.128858,     0.322144,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.033791,     0.084477,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.046599,     0.116498,    8.597803,  21.494507,   "RUNNING",                   0),
    (0.081845,     0.204613,    8.597803,  21.494507,   "RUNNING",                   0),
    # ── Arrivo (primo evento: waitingConfirmation.robot = false) ─────────────
    (-1,          -1,           -1,        -1,          "ARRIVED_AT_DESTINATION",  154),
    # ── Arrivo (secondo evento: waitingConfirmation.robot = true) ────────────
    (-1,          -1,           -1,        -1,          "ARRIVED_AT_DESTINATION",  154),
]

# waitingConfirmation.robot diventa True solo nell'ultimo step
WAITING_ROBOT = [False] * (len(NAV_STEPS) - 1) + [True]


def make_nav_payload(
    rem_len: float,
    rem_time: float,
    tot_len: float,
    tot_time: float,
    status_code: str,
    destination_id: int,
    waiting_robot: bool,
) -> dict:
    """Costruisce il payload di un evento navigationState reale."""
    nav_state = status_code if status_code != "ARRIVED_AT_DESTINATION" else "ARRIVEDATDESTINATION"
    return {
        "bt_address": BT_ADDRESS,
        "changed_path": f"robots/{BT_ADDRESS}",
        "node": {
            "name": "navigationState",
            "value": {
                "description": "",
                "destinationId": destination_id,
                "remainingLengthEstimate": rem_len,
                "remainingTimeEstimate": rem_time,
                "scheduleId": 0,
                "statusCode": status_code,
                "totalLengthEstimate": tot_len,
                "totalTimeEstimate": tot_time,
                "waitingConfirmation": {
                    "api": False,
                    "robot": waiting_robot,
                },
            },
        },
        "currentNavigationTask": {
            "currentPoint": POINT_ID,
            "currentState": nav_state,
            "currentTaskId": TASK_ID,
            "nextPointIds": [POINT_ID],
        },
        "lastTaskOutcome": LAST_TASK_OUTCOME,
    }


def build_pubsub_push_message(payload: dict, msg_id: str) -> dict:
    """Avvolge il payload nel formato Pub/Sub push con attributi reali."""
    data_bytes = json.dumps(payload).encode("utf-8")
    data_b64 = base64.b64encode(data_bytes).decode("utf-8")
    return {
        "message": {
            "data": data_b64,
            "messageId": msg_id,
            "publishTime": datetime.now(timezone.utc).isoformat(),
            "attributes": {
                "bt_address": BT_ADDRESS,
                "node_name": "navigationState",
            },
        },
        "subscription": SUBSCRIPTION,
    }


def send_step(step_index: int, payload: dict, label: str) -> bool:
    msg_id = f"simulated-nav-{step_index:03d}"
    message = build_pubsub_push_message(payload, msg_id)

    print(f"[{step_index+1:02d}/{len(NAV_STEPS)}] → {label}")
    try:
        resp = requests.post(
            WEBHOOK_URL,
            json=message,
            headers={"Content-Type": "application/json"},
            timeout=5,
        )
        print(f"         ← HTTP {resp.status_code}")
        return True
    except requests.exceptions.ConnectionError:
        print("         ✗ Connessione rifiutata — assicurati che il receiver sia in ascolto.")
        return False
    except requests.exceptions.Timeout:
        print("         ✗ Timeout — il receiver non ha risposto in 5 secondi.")
        return False


def run_sequence(delay: float = 1.0):
    """
    Invia l'intera sequenza di eventi con il delay indicato tra un evento e l'altro.
    Il delay di default (1 s) riproduce la cadenza osservata nel log reale.
    """
    print(f"Robot    : {BT_ADDRESS}")
    print(f"Task ID  : {TASK_ID}")
    print(f"Endpoint : {WEBHOOK_URL}")
    print(f"Steps    : {len(NAV_STEPS)}  (delay {delay} s)\n")

    for i, (rem_len, rem_time, tot_len, tot_time, status, dest_id) in enumerate(NAV_STEPS):
        waiting_robot = WAITING_ROBOT[i]
        payload = make_nav_payload(
            rem_len, rem_time, tot_len, tot_time, status, dest_id, waiting_robot
        )

        if status == "RUNNING":
            label = (
                f"RUNNING  rem={rem_len:.3f} m  {rem_time:.2f} s"
                if rem_len >= 0
                else "RUNNING  (avvio task, stime non ancora disponibili)"
            )
        else:
            label = f"ARRIVED_AT_DESTINATION  dest={dest_id}  robot_ack={waiting_robot}"

        ok = send_step(i, payload, label)
        if not ok:
            break

        if i < len(NAV_STEPS) - 1:
            time.sleep(delay)

    print("\nSequenza completata.")


if __name__ == "__main__":
    run_sequence(delay=1.0)
