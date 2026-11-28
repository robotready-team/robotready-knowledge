"""
webhook_sender.py
Simula un evento Pub/Sub push verso il tuo endpoint webhook locale.
Utile per testare il receiver senza aspettare eventi reali dal robot.
"""

import json
import base64
import requests
from datetime import datetime, timezone

# ─── Configurazione ───────────────────────────────────────────────────────────
WEBHOOK_URL = "https://robotready.duckdns.org/webhook"
# ──────────────────────────────────────────────────────────────────────────────

def make_robot_payload(bt_address: str) -> dict:
    """
    Costruisce un payload che imita quello che il robot manda su all_robot.
    Basato sui campi di GetRobotResponse dell'API.
    Modifica i valori per simulare scenari diversi.
    """
    return {
        "bt_address": bt_address,
        "topic": "all_robot",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "robotModel": "S100",
        "isDoingTask": False,
        "chargeState": {
            "chargeAmount": 85,
            "statusCode": "CHARGING"
        },
        "motorsState": {
            "statusCode": 0,
            "statusDescription": "IDLE",
            "emergencyButtonActivated": False,
            "emergencyRemoteActivated": False
        },
        "navigationState": {
            "statusCode": "IDLE",
            "description": "Robot fermo",
            "destinationId": 0,
            "remainingLengthEstimate": 0.0,
            "remainingTimeEstimate": 0.0,
            "totalLengthEstimate": 0.0,
            "totalTimeEstimate": 0.0,
            "scheduleId": 0
        },
        "positionState": {
            "locationAcquired": True,
            "x": 1.23,
            "y": 4.56,
            "rotation": 0.78
        },
        "connection_robot": {
            "is_connected": True,
            "connection_date": int(datetime.now(timezone.utc).timestamp() * 1000)
        }
    }


def build_pubsub_push_message(payload: dict) -> dict:
    """
    Avvolge il payload nel formato Pub/Sub push che Google invia al webhook.
    Il dato viene codificato in base64 dentro message.data.
    """
    data_bytes = json.dumps(payload).encode("utf-8")
    data_b64 = base64.b64encode(data_bytes).decode("utf-8")

    return {
        "message": {
            "data": data_b64,
            "messageId": "simulated-msg-001",
            "publishTime": datetime.now(timezone.utc).isoformat(),
            "attributes": {
                "topic": "all_robot",
                "bt_address": payload.get("bt_address", "")
            }
        },
        "subscription": "projects/amico-on-cloud/subscriptions/simulated-sub"
    }


def send_event(bt_address: str = "00:11:22:33:44:55"):
    payload = make_robot_payload(bt_address)
    message = build_pubsub_push_message(payload)

    print(f"→ Invio evento 'all_robot' per robot {bt_address}")
    print(f"  URL: {WEBHOOK_URL}")
    print(f"  Payload:\n{json.dumps(payload, indent=2)}\n")

    try:
        response = requests.post(
            WEBHOOK_URL,
            json=message,
            headers={"Content-Type": "application/json"},
            timeout=5
        )
        print(f"← Risposta: HTTP {response.status_code}")
        if response.text:
            print(f"  Body: {response.text}")
    except requests.exceptions.ConnectionError:
        print("✗ Connessione rifiutata — assicurati che il receiver sia in ascolto.")
    except requests.exceptions.Timeout:
        print("✗ Timeout — il receiver non ha risposto in 5 secondi.")


if __name__ == "__main__":
    send_event(bt_address="00:11:22:33:44:55")
