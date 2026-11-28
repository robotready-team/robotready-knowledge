"""
Ascensore – client Python per la pulsantiera Android (MainActivity.java)

Il server Java espone due endpoint su http://127.0.0.1:8082:
  GET  /stato   → JSON con lo stato corrente dell'ascensore
  POST /chiama  → JSON {"piano": <int|str>} per chiamare l'ascensore a un piano

Uso rapido:
    a = Ascensore()
    print(a.get_stato())
    print(a.post_chiama(5))
    print(a.post_chiama("terra"))
"""

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Strutture dati
# ---------------------------------------------------------------------------

@dataclass
class StatoAscensore:
    """Risposta di GET /stato."""
    stato: str                          # "presente" | "occupato"
    piano: int                          # piano attuale dell'ascensore
    nome_piano: str                     # "terra", "primo", …
    piano_pulsantiera: int              # piano dove si trova questa pulsantiera
    in_movimento: bool
    chiamata_in_corso: bool
    destinazione: Optional[int]         # None se fermo
    raw: dict = field(repr=False)       # JSON grezzo originale

    @classmethod
    def da_dict(cls, d: dict) -> "StatoAscensore":
        return cls(
            stato=d["stato"],
            piano=d["piano"],
            nome_piano=d["nome_piano"],
            piano_pulsantiera=d["piano_pulsantiera"],
            in_movimento=d["in_movimento"],
            chiamata_in_corso=d["chiamata_in_corso"],
            destinazione=d.get("destinazione"),
            raw=d,
        )


@dataclass
class RispostaChiama:
    """Risposta di POST /chiama."""
    accettata: bool
    motivo: str
    piano_richiesto: int
    nome_piano_richiesto: str
    piano: int                          # piano attuale al momento della risposta
    nome_piano: str
    in_movimento: bool
    destinazione: Optional[int]
    raw: dict = field(repr=False)

    @classmethod
    def da_dict(cls, d: dict) -> "RispostaChiama":
        return cls(
            accettata=d["accettata"],
            motivo=d.get("motivo", ""),
            piano_richiesto=d["piano_richiesto"],
            nome_piano_richiesto=d["nome_piano_richiesto"],
            piano=d["piano"],
            nome_piano=d["nome_piano"],
            in_movimento=d["in_movimento"],
            destinazione=d.get("destinazione"),
            raw=d,
        )


# ---------------------------------------------------------------------------
# Classe principale
# ---------------------------------------------------------------------------

class Ascensore:
    """
    Client per la pulsantiera di un ascensore Android.

    Parameters
    ----------
    host : str
        Indirizzo IP del dispositivo Android (default: 127.0.0.1 → ADB forward).
    porta : int
        Porta HTTP (deve corrispondere a PORTA_HTTP in MainActivity.java, default 8082).
    timeout : float
        Timeout in secondi per ogni richiesta HTTP (default 5).
    """

    PIANO_NOMI = [
        "terra", "primo", "secondo", "terzo", "quarto", "quinto",
        "sesto", "settimo", "ottavo", "nono", "decimo",
    ]

    def __init__(
        self,
        host: str = "127.0.0.1",
        porta: int = 8082,
        timeout: float = 5.0,
    ) -> None:
        host = str(host).strip().removeprefix("http://").rstrip("/")
        if ":" in host:  # "ip:porta" -> la porta indicata nell'indirizzo ha la precedenza
            host, _, porta_str = host.rpartition(":")
            porta = int(porta_str)
        self.base_url = f"http://{host}:{porta}"
        self.timeout = timeout

    # ------------------------------------------------------------------
    # GET /stato
    # ------------------------------------------------------------------

    def get_stato(self) -> StatoAscensore:
        """
        Recupera lo stato attuale dell'ascensore.

        Returns
        -------
        StatoAscensore
            Oggetto con piano, stato ("presente"/"occupato"), movimento, ecc.

        Raises
        ------
        urllib.error.URLError
            Se il server non è raggiungibile.
        ValueError
            Se la risposta non è JSON valido o mancano campi obbligatori.
        """
        dati = self._get("/stato")
        return StatoAscensore.da_dict(dati)

    # ------------------------------------------------------------------
    # POST /chiama
    # ------------------------------------------------------------------

    def post_chiama(self, piano: Any) -> RispostaChiama:
        """
        Chiama l'ascensore a un dato piano.

        Parameters
        ----------
        piano : int | str
            Numero intero (es. 5) oppure nome italiano del piano
            (es. "terra", "primo", "secondo", …).

        Returns
        -------
        RispostaChiama
            Indica se la chiamata è stata accettata e il motivo.

        Raises
        ------
        urllib.error.URLError
            Se il server non è raggiungibile.
        ValueError
            Se la risposta non è JSON valido.
        """
        corpo = {"piano": piano}
        dati = self._post("/chiama", corpo)
        return RispostaChiama.da_dict(dati)

    # ------------------------------------------------------------------
    # Metodi di comodo
    # ------------------------------------------------------------------

    def presente(self) -> bool:
        """True se l'ascensore è attualmente al piano della pulsantiera."""
        return self.get_stato().stato == "presente"

    def chiama_e_attendi(
        self,
        piano: Any,
        *,
        poll_interval: float = 1.0,
        max_attesa: float = 120.0,
    ) -> bool:
        """
        Chiama l'ascensore e aspetta (polling) finché non arriva al piano richiesto.

        Parameters
        ----------
        piano : int | str
            Piano di destinazione.
        poll_interval : float
            Secondi tra una verifica e l'altra (default 1).
        max_attesa : float
            Timeout totale in secondi (default 120).

        Returns
        -------
        bool
            True se l'ascensore è arrivato entro il timeout, False altrimenti.
        """
        import time

        risposta = self.post_chiama(piano)
        if not risposta.accettata:
            return False

        # Normalizza il piano richiesto a intero
        piano_int = self._normalizza_piano(piano)

        inizio = time.monotonic()
        while time.monotonic() - inizio < max_attesa:
            stato = self.get_stato()
            if stato.piano == piano_int and not stato.in_movimento:
                return True
            time.sleep(poll_interval)
        return False

    def libero(self) -> bool:
        """True se l'ascensore è fermo e nessuna chiamata è in corso."""
        stato = self.get_stato()
        return not stato.in_movimento and not stato.chiamata_in_corso

    # ------------------------------------------------------------------
    # Operazioni da config JSON (chiamato dall'orchestratore)
    # ------------------------------------------------------------------

    PIANO_NON_RAGGIUNTO = 255

    @classmethod
    def ascensore_manager(
        cls,
        config: Any,
        poll_interval: float = 1.0,
        attesa_tentativi: float = 3.0,
    ) -> int:
        """
        Esegue in sequenza le operazioni di un config "api_ascensore":

            {"type": "api_ascensore", "ip_addr": "192.168.1.133",
             "operazioni": [{"azione": "verifica_se_è_libero", "ripeti": "100"},
                            {"azione": "chiama_e_attendi", "piano": "5"}]}

        Azioni:
          verifica_se_è_libero  fermo e senza chiamate in corso (GET /stato); se occupato
                                ritenta fino a "ripeti" volte (numero, oppure "sempre" =
                                senza limite; default 1) ogni `attesa_tentativi` s, poi fallisce
          chiama_e_attendi      chiama al "piano" e attende l'arrivo (vedi chiama_e_attendi),
                                con polling ogni `poll_interval` s

        Il config è validato per intero prima di eseguire qualsiasi operazione.

        Parameters
        ----------
        config : dict | str
            Config come dict o stringa JSON.

        Returns
        -------
        int
            Il piano dell'ascensore dopo l'ultima operazione, oppure
            PIANO_NON_RAGGIUNTO (255) alla prima operazione che fallisce.

        Raises
        ------
        ValueError
            Se il config non è valido.
        """
        if isinstance(config, str):
            config = json.loads(config)
        if config.get("type") != "api_ascensore":
            raise ValueError(f"type non supportato: {config.get('type')!r}")
        ascensore = cls(host=config["ip_addr"])

        # (azione, argomento): tentativi (int, None = sempre) oppure piano (int)
        sequenza = []
        for op in config["operazioni"]:
            azione = op.get("azione")
            if azione == "verifica_se_è_libero":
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
                sequenza.append((azione, tentativi))
            elif azione == "chiama_e_attendi":
                piano_int = ascensore._normalizza_piano(op.get("piano"))
                if piano_int is None:
                    raise ValueError(f"Piano non valido: {op}")
                sequenza.append((azione, piano_int))
            else:
                raise ValueError(f"Operazione non valida: {op}")

        piano = cls.PIANO_NON_RAGGIUNTO
        for azione, arg in sequenza:
            try:
                if azione == "verifica_se_è_libero":
                    if not ascensore._verifica_se_libero(arg, attesa_tentativi):
                        print("Ascensore: non libero")
                        return cls.PIANO_NON_RAGGIUNTO
                    piano = ascensore.get_stato().piano
                    print(f"Ascensore: libero al piano {piano}")
                else:
                    print(f"Ascensore: chiama e attendi piano {arg}")
                    if not ascensore.chiama_e_attendi(arg, poll_interval=poll_interval):
                        print(f"Ascensore: piano {arg} non raggiunto")
                        return cls.PIANO_NON_RAGGIUNTO
                    piano = arg
                    print(f"Ascensore: arrivato al piano {piano}")
            except (urllib.error.URLError, ValueError, KeyError) as exc:
                print(f"Ascensore: errore in {azione}: {exc}")
                return cls.PIANO_NON_RAGGIUNTO
        return piano

    def _verifica_se_libero(self, tentativi: Optional[int], attesa: float) -> bool:
        """Controlla fino a `tentativi` volte (None = senza limite) che l'ascensore
        sia libero, attendendo `attesa` secondi fra un tentativo e l'altro.
        Un errore di rete conta come tentativo fallito."""
        limite = "" if tentativi is None else f"/{tentativi}"
        n = 0
        while True:
            n += 1
            try:
                if self.libero():
                    return True
                print(f"Ascensore: occupato (tentativo {n}{limite})")
            except (urllib.error.URLError, ValueError, KeyError) as exc:
                print(f"Ascensore: errore (tentativo {n}{limite}): {exc}")
            if tentativi is not None and n >= tentativi:
                return False
            time.sleep(attesa)

    # ------------------------------------------------------------------
    # Helpers HTTP interni
    # ------------------------------------------------------------------

    def _get(self, path: str) -> dict:
        url = self.base_url + path
        req = urllib.request.Request(url, method="GET")
        return self._esegui(req)

    def _post(self, path: str, corpo: dict) -> dict:
        url = self.base_url + path
        dati = json.dumps(corpo).encode("utf-8")
        req = urllib.request.Request(
            url,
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
            # Il server Java può restituire 400/500 con JSON utile nel body
            corpo = e.read().decode("utf-8")
        try:
            return json.loads(corpo)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Risposta non JSON: {corpo!r}") from exc

    def _normalizza_piano(self, piano: Any) -> Optional[int]:
        """Converte nome o numero piano → intero. None se non riconosciuto."""
        if isinstance(piano, int):
            return piano
        if isinstance(piano, str):
            s = piano.strip().lower()
            for i, nome in enumerate(self.PIANO_NOMI):
                if nome == s:
                    return i
            try:
                return int(s)
            except ValueError:
                return None
        return None

    # ------------------------------------------------------------------
    # __repr__
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return f"Ascensore(base_url={self.base_url!r}, timeout={self.timeout})"


# ---------------------------------------------------------------------------
# Demo / utilizzo da riga di comando
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    a = Ascensore()

    if len(sys.argv) == 1:
        # Solo GET /stato
        try:
            s = a.get_stato()
            print("=== Stato ascensore ===")
            print(f"  Piano corrente  : {s.piano:02d} ({s.nome_piano})")
            print(f"  Stato           : {s.stato.upper()}")
            print(f"  In movimento    : {s.in_movimento}")
            print(f"  Chiamata cors.  : {s.chiamata_in_corso}")
            print(f"  Destinazione    : {s.destinazione}")
            print(f"  Piano pulsant.  : {s.piano_pulsantiera}")
        except Exception as exc:
            print(f"Errore GET /stato: {exc}", file=sys.stderr)
            sys.exit(1)

    elif len(sys.argv) == 3 and sys.argv[1] == "chiama":
        # POST /chiama <piano>
        piano_arg = sys.argv[2]
        try:
            piano_arg = int(piano_arg)
        except ValueError:
            pass  # stringa come "terra"
        try:
            r = a.post_chiama(piano_arg)
            print("=== Risposta POST /chiama ===")
            print(f"  Accettata       : {r.accettata}")
            print(f"  Motivo          : {r.motivo}")
            print(f"  Piano richiesto : {r.piano_richiesto} ({r.nome_piano_richiesto})")
            print(f"  Piano attuale   : {r.piano} ({r.nome_piano})")
            print(f"  In movimento    : {r.in_movimento}")
            print(f"  Destinazione    : {r.destinazione}")
        except Exception as exc:
            print(f"Errore POST /chiama: {exc}", file=sys.stderr)
            sys.exit(1)

    else:
        print("Uso:")
        print("  python ascensore.py                   # GET /stato")
        print("  python ascensore.py chiama <piano>    # POST /chiama")
        print("Esempio: python ascensore.py chiama 3")
        print("         python ascensore.py chiama terra")
