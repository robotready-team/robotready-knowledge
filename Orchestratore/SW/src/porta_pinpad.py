"""
PinPad – client Python per la serratura Android (MainActivity.java / doorpin)

Il server Java espone due endpoint su http://127.0.0.1:8080:
  GET  /api/status  → JSON {"open": true|false}
  POST /api/pin     → JSON {"pin": "XXXX"} per tentare l'apertura

Uso rapido:
    p = PinPad()
    print(p.get_status())
    print(p.post_pin("1234"))
"""

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Strutture dati
# ---------------------------------------------------------------------------

@dataclass
class StatoPorta:
    """Risposta di GET /api/status."""
    aperta: bool          # True se la porta è attualmente aperta
    raw: dict = field(repr=False)

    @classmethod
    def da_dict(cls, d: dict) -> "StatoPorta":
        return cls(
            aperta=d["open"],
            raw=d,
        )

    def __str__(self) -> str:
        return "APERTA" if self.aperta else "CHIUSA"


@dataclass
class RispostaPIN:
    """Risposta di POST /api/pin."""
    ok: bool              # True = PIN corretto, porta aperta
    message: str          # "Porta aperta" | "PIN errato"
    errore: Optional[str] # presente solo in caso di richiesta malformata (HTTP 400)
    raw: dict = field(repr=False)

    @classmethod
    def da_dict(cls, d: dict) -> "RispostaPIN":
        return cls(
            ok=d.get("ok", False),
            message=d.get("message", ""),
            errore=d.get("error"),
            raw=d,
        )

    def __str__(self) -> str:
        if self.errore:
            return f"ERRORE: {self.errore}"
        return f"{'✓' if self.ok else '✗'} {self.message}"


# ---------------------------------------------------------------------------
# Classe principale
# ---------------------------------------------------------------------------

class PinPad:
    """
    Client per la serratura PIN Android (doorpin).

    Parameters
    ----------
    host : str
        Indirizzo IP del dispositivo Android (default: 127.0.0.1 → ADB forward).
    porta : int
        Porta HTTP (deve corrispondere a HTTP_PORT in MainActivity.java, default 8080).
    timeout : float
        Timeout in secondi per ogni richiesta HTTP (default 5).
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        porta: int = 8080,
        timeout: float = 5.0,
    ) -> None:
        host = str(host).strip().removeprefix("http://").rstrip("/")
        if ":" in host:  # "ip:porta" -> la porta indicata nell'indirizzo ha la precedenza
            host, _, porta_str = host.rpartition(":")
            porta = int(porta_str)
        self.base_url = f"http://{host}:{porta}"
        self.timeout = timeout

    # ------------------------------------------------------------------
    # GET /api/status
    # ------------------------------------------------------------------

    def get_status(self) -> StatoPorta:
        """
        Recupera lo stato attuale della porta.

        Returns
        -------
        StatoPorta
            Oggetto con campo ``aperta`` (bool).

        Raises
        ------
        urllib.error.URLError
            Se il server non è raggiungibile.
        ValueError
            Se la risposta non è JSON valido.
        """
        dati = self._get("/api/status")
        return StatoPorta.da_dict(dati)

    # ------------------------------------------------------------------
    # POST /api/pin
    # ------------------------------------------------------------------

    def post_pin(self, pin: str) -> RispostaPIN:
        """
        Invia un PIN per tentare l'apertura della porta.

        Parameters
        ----------
        pin : str | int
            Codice a 4 cifre (es. "1234" oppure 1234).

        Returns
        -------
        RispostaPIN
            ``ok=True`` se il PIN è corretto e la porta si è aperta.

        Raises
        ------
        urllib.error.URLError
            Se il server non è raggiungibile.
        ValueError
            Se la risposta non è JSON valido.
        """
        corpo = {"pin": str(pin)}
        dati = self._post("/api/pin", corpo)
        return RispostaPIN.da_dict(dati)

    # ------------------------------------------------------------------
    # Metodi di comodo
    # ------------------------------------------------------------------

    def aperta(self) -> bool:
        """Shortcut: True se la porta è attualmente aperta."""
        return self.get_status().aperta

    def apri(self, pin: str) -> bool:
        """
        Tenta di aprire la porta con il PIN fornito.

        Returns
        -------
        bool
            True se la porta è stata aperta, False se il PIN è errato.
        """
        return self.post_pin(pin).ok

    def apri_e_attendi(
        self,
        pin: str,
        *,
        poll_interval: float = 1.0,
        max_attesa: float = 15.0,
    ) -> bool:
        """
        Invia il PIN e aspetta (polling) finché la porta non risulta aperta.

        Parameters
        ----------
        pin : str
            Codice a 4 cifre.
        poll_interval : float
            Secondi tra una verifica e l'altra (default 1).
        max_attesa : float
            Timeout totale in secondi (default 15, > OPEN_SECONDS=10 del server).

        Returns
        -------
        bool
            True se la porta è risultata aperta entro il timeout.
        """
        import time

        risposta = self.post_pin(pin)
        if not risposta.ok:
            return False

        inizio = time.monotonic()
        while time.monotonic() - inizio < max_attesa:
            if self.get_status().aperta:
                return True
            time.sleep(poll_interval)
        return False

    # ------------------------------------------------------------------
    # Operazioni da config JSON (chiamato dall'orchestratore)
    # ------------------------------------------------------------------

    @classmethod
    def pinpad_manager(cls, config) -> bool:
        """
        Esegue in sequenza le operazioni di un config "api_pinpad":

            {"type": "api_pinpad", "ip_addr": "127.0.0.1",
             "operazioni": [{"azione": "verifica_stato_porta", "ripeti": "100", "delay": 2},
                            {"azione": "inserisci_pin", "pin": "0000", "delay": 2},
                            {"azione": "inserisci_pin", "pin": "1234", "delay": 0}]}

        Azioni:
          verifica_stato_porta  porta aperta -> esito positivo, senza eseguire le operazioni
                                successive; porta chiusa -> prosegue. Se la lettura fallisce
                                (es. pinpad irraggiungibile) ritenta fino a "ripeti" volte
                                (numero, oppure "sempre" = senza limite; default 1), poi fallisce
          inserisci_pin         invia "pin"; un PIN errato non ferma la sequenza

        "delay": secondi di attesa dopo ogni esecuzione, prima della successiva (default 0).
        Il config è validato per intero prima di eseguire qualsiasi operazione.

        Parameters
        ----------
        config : dict | str
            Config come dict o stringa JSON.

        Returns
        -------
        bool
            True se una verifica trova la porta aperta o se l'ultimo inserisci_pin
            apre la porta; False altrimenti.

        Raises
        ------
        ValueError
            Se il config non è valido.
        """
        if isinstance(config, str):
            config = json.loads(config)
        if config.get("type") != "api_pinpad":
            raise ValueError(f"type non supportato: {config.get('type')!r}")
        pinpad = cls(host=config["ip_addr"])

        # (azione, argomento, delay): argomento = tentativi (int, None = sempre) oppure pin (str)
        sequenza = []
        for op in config["operazioni"]:
            azione = op.get("azione")
            try:
                delay = float(op.get("delay", 0))
            except (TypeError, ValueError):
                delay = -1
            if delay < 0:
                raise ValueError(f"delay non valido: {op}")
            if azione == "verifica_stato_porta":
                ripeti = op.get("ripeti", 1)
                if ripeti == "sempre":
                    tentativi = None
                else:
                    try:
                        tentativi = int(ripeti)
                    except (TypeError, ValueError):
                        tentativi = 0
                    if tentativi < 1:
                        raise ValueError(f"ripeti non valido: {op}")
                sequenza.append((azione, tentativi, delay))
            elif azione == "inserisci_pin":
                pin = str(op.get("pin") or "")
                if not pin:
                    raise ValueError(f"pin mancante: {op}")
                sequenza.append((azione, pin, delay))
            else:
                raise ValueError(f"Operazione non valida: {op}")

        esito = False
        for azione, arg, delay in sequenza:
            if azione == "verifica_stato_porta":
                aperta = pinpad._verifica_stato_porta(arg, delay)
                if aperta is None:
                    print("PinPad: stato porta non disponibile")
                    return False
                if aperta:
                    print("PinPad: porta APERTA -> esito positivo")
                    return True
                print("PinPad: porta CHIUSA -> prosegue")
            else:
                try:
                    risposta = pinpad.post_pin(arg)
                    print(f"PinPad: PIN {arg} -> {risposta}")
                    esito = risposta.ok
                except (urllib.error.URLError, ValueError) as exc:
                    print(f"PinPad: errore inserendo il PIN {arg}: {exc}")
                    esito = False
            time.sleep(delay)
        return esito

    def _verifica_stato_porta(self, tentativi: Optional[int], delay: float) -> Optional[bool]:
        """Legge lo stato della porta ritentando fino a `tentativi` volte (None = senza
        limite) se la lettura fallisce. Ritorna True/False (aperta/chiusa), None se
        nessuna lettura è riuscita."""
        limite = "" if tentativi is None else f"/{tentativi}"
        n = 0
        while True:
            n += 1
            try:
                return self.get_status().aperta
            except (urllib.error.URLError, ValueError, KeyError) as exc:
                print(f"PinPad: errore lettura stato (tentativo {n}{limite}): {exc}")
            if tentativi is not None and n >= tentativi:
                return None
            time.sleep(delay)

    # ------------------------------------------------------------------
    # Helpers HTTP interni
    # ------------------------------------------------------------------

    def _get(self, path: str) -> dict:
        req = urllib.request.Request(self.base_url + path, method="GET")
        return self._esegui(req)

    def _post(self, path: str, corpo: dict) -> dict:
        dati = json.dumps(corpo).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=dati,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        return self._esegui(req)

    def _esegui(self, req: urllib.request.Request) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                corpo = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            # Il server risponde con JSON utile anche in caso di 400/401
            corpo = e.read().decode("utf-8")
        try:
            return json.loads(corpo)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Risposta non JSON: {corpo!r}") from exc

    # ------------------------------------------------------------------
    # __repr__
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return f"PinPad(base_url={self.base_url!r}, timeout={self.timeout})"


# ---------------------------------------------------------------------------
# Demo / utilizzo da riga di comando
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    p = PinPad()

    if len(sys.argv) == 1:
        # Solo GET /api/status
        try:
            s = p.get_status()
            print("=== Stato porta ===")
            print(f"  Stato : {s}")
        except Exception as exc:
            print(f"Errore GET /api/status: {exc}", file=sys.stderr)
            sys.exit(1)

    elif len(sys.argv) == 3 and sys.argv[1] == "pin":
        # POST /api/pin <codice>
        try:
            r = p.post_pin(sys.argv[2])
            print("=== Risposta POST /api/pin ===")
            print(f"  Esito   : {r}")
            print(f"  ok      : {r.ok}")
            print(f"  message : {r.message}")
            if r.errore:
                print(f"  errore  : {r.errore}")
        except Exception as exc:
            print(f"Errore POST /api/pin: {exc}", file=sys.stderr)
            sys.exit(1)

    else:
        print("Uso:")
        print("  python porta_pinpad.py              # GET /api/status")
        print("  python porta_pinpad.py pin <codice> # POST /api/pin")
        print("Esempio: python porta_pinpad.py pin 1234")
