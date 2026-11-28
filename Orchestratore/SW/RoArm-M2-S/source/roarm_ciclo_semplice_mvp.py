"""
RoArm-M2-S, pick&place semplice.

Sequenza:
  1. pinza aperta, va sopra lo stelo e scende sul piano
  2. chiude la pinza, aspetta che sia chiusa del tutto + 2 s
  3. solleva leggermente l'oggetto
  4. ruota di 90 gradi attorno alla base, alla stessa distanza e quota, pinza chiusa
  5. riscende alla quota della presa
  6. SOLO ORA apre la pinza, aspetta 2 s
  7. sale

L'oggetto va messo dove il braccio scende nel passo 1: a R mm davanti alla base.
Per trovare il punto: python roarm_ciclo_semplice.py presa, senza oggetto.

Requisito:  pip install requests   (PC e braccio sulla stessa rete Wi-Fi)
Avvio:      python roarm_ciclo_semplice.py presa    solo presa: sopra lo stelo, scende, chiude, si ferma
            python roarm_ciclo_semplice.py          ciclo completo
            python roarm_ciclo_semplice.py pinza    prova solo la pinza, braccio fermo

Se il braccio non arriva dove deve, o si riavvia, lo script si FERMA e lo scrive.
Non riprova mai da solo.
Stop:       Ctrl+C. Arresto vero = interruttore di alimentazione sul braccio.
"""
import json
import math
import sys
import time
import requests

IP = "192.168.0.103"

# ---------------- Parametri ----------------
R = 340.0           # mm, distanza della presa dall'asse del busto
Z_BASSO = -76.0     # mm, quota della punta nel punto di presa/posa.
                    # Se la pinza arriva troppo vicino al tavolo, alza questo numero (es. -60)
Z_ALTO = 40.0       # mm, quota di avvicinamento e uscita: circa 5 cm sopra la punta dello stelo,
                    # cosi' il braccio arriva sopra il piedino e scende in verticale senza urtarlo
AVANZA = 200.0      # mm, prima di rilasciare avanza in avanti, stesso angolo e stessa quota
R_MAX = 505.0       # mm, distanza massima dalla base (braccio quasi disteso: portata ~516 mm)
DISLIVELLO = 30.0   # mm, il piano di posa e' 3 cm piu' in alto di quello di presa
SOLLEVA = 150.0     # mm, sollevamento comandato. Con l'oggetto il braccio disteso
                    # cede di 1-2 cm, quindi il sollevamento reale e' minore
CEDIMENTO = 50.0    # mm, quanto il braccio puo' restare sotto la quota comandata
                    # quando porta l'oggetto (salita, rotazione, discesa)
ROTAZIONE = -145.0  # gradi, +90 = posa a sinistra, -90 = posa a destra
VEL = 0.3           # velocita' dei movimenti in x y z (0.25 = valore degli esempi Waveshare)
VEL_RUOTA = 0.4     # (non piu' usato)
RITORNO = 60.0      # gradi, giro al contrario dopo il rilascio, prima del riposo verticale
T_RUOTA = 2.5       # s, durata della rotazione: movimento unico e continuo lungo l'arco
T_AVANZA = 1.0      # s, durata dell'avanzamento prima del rilascio
DT = 0.05           # s, intervallo tra i punti della traiettoria
APERTA = 1.2        # rad, pinza aperta
CHIUSA = 3.0        # rad, pinza quasi chiusa: resta aperta di pochi mm (3.14 = chiusa del tutto)
STRETTA = 0.12      # rad, quanto oltre il punto di contatto si comanda la pinza
                    # una volta sull'oggetto. Piu' alto = stringe di piu'.
                    # NON comandare 3.14 con l'oggetto in presa: il servo va in
                    # stallo, scatta la protezione e la pinza si molla.
ATTESA_PINZA = 2.0  # s, attesa da fermo DOPO che la pinza ha finito di chiudersi/aprirsi

S = requests.Session()
PRESA = {"t": CHIUSA}
ULTIMO = {}             # ultima posizione comandata (x, y, z)   # angolo a cui tenere la pinza dopo il pick


class Stop(Exception):
    pass


# ---------------- Comunicazione ----------------
def invia(cmd, timeout=20):
    payload = json.dumps(cmd, separators=(",", ":"))
    return S.get(f"http://{IP}/js", params={"json": payload}, timeout=timeout).text


def leggi():
    testo = invia({"T": 105}, timeout=5)
    return json.loads(testo[testo.find("{"): testo.rfind("}") + 1])


# ---------------- Movimenti ----------------
def vai(x, y, z, t, toll_z=12.0, vel=None, passaggio=False, solo_xy=False):
    """Porta la punta in x y z (mm) con la pinza all'angolo t, e aspetta che arrivi.
    toll_z: tolleranza in quota. Con l'oggetto in presa si usa CEDIMENTO.
    passaggio=True: punto intermedio di una traiettoria, si prosegue appena e' vicino
    in pianta, senza aspettare che si fermi (movimento fluido)."""
    invia({"T": 104, "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
           "t": round(t, 3), "spd": vel or VEL})
    ULTIMO.update(x=x, y=y, z=z)
    fine = time.time() + 8
    prec, fermo = None, 0
    while time.time() < fine:
        st = leggi()
        dxy, dz = math.hypot(st["x"] - x, st["y"] - y), abs(st["z"] - z)
        if solo_xy and dxy < 8:
            return st                                    # arrivato in pianta: non aspetto l'assestamento
        if passaggio and dxy < 25 and dz < toll_z:
            return st                                    # punto di passaggio superato
        if dxy < 12 and dz < 12:
            return st                                    # arrivato
        if dxy < 12 and dz < toll_z:
            # quasi arrivato in quota (cede sotto il peso): accetto solo se e' fermo
            if prec is not None and abs(st["z"] - prec) < 1.0:
                fermo += 1
                if fermo >= 3:
                    return st
            else:
                fermo = 0
            prec = st["z"]
        time.sleep(0.1 if passaggio else 0.15)
    controlla_riavvio(st)
    raise Stop(f"il braccio non e' arrivato: e' a x={st['x']:.0f} y={st['y']:.0f} z={st['z']:.0f}, "
               f"doveva andare a x={x:.0f} y={y:.0f} z={z:.0f}")


def controlla_riavvio(st):
    if st["z"] > 400:
        raise Stop(f"il braccio e' tornato nella posa di accensione (z={st['z']:.0f}): "
                   "si e' RIAVVIATO durante il movimento. Problema di alimentazione/scheda, "
                   "non di codice.")


def ruota(da_gradi, a_gradi, z, t_pinza, passo=22.0):
    """Ruota attorno all'asse della base a raggio R e quota z costanti, pinza ferma a t_pinza.
    Stesso comando della presa (T:104), un punto ogni 'passo' gradi lungo l'arco."""
    n = max(1, int(round(abs(a_gradi - da_gradi) / passo)))
    for i in range(1, n + 1):
        a = math.radians(da_gradi + (a_gradi - da_gradi) * i / n)
        vai(R * math.cos(a), R * math.sin(a), z, t_pinza, CEDIMENTO,
            vel=VEL_RUOTA, passaggio=(i < n))


def pinza(x, y, z, angolo):
    """Chiude o apre la pinza restando fermo in x y z.
    Aspetta che la pinza abbia finito davvero (arrivata all'angolo, oppure ferma
    sull'oggetto), poi resta fermo altri ATTESA_PINZA secondi. Solo dopo si riparte."""
    if angolo == CHIUSA:
        # 2 mm di spostamento: con spostamento zero il firmware puo' ignorare il comando
        invia({"T": 104, "x": round(x, 1), "y": round(y, 1), "z": round(z - 2.0, 1),
               "t": round(angolo, 3), "spd": VEL})
    else:
        # apertura: solo la pinza, il braccio non riceve nessun comando e resta fermo
        invia({"T": 106, "cmd": round(angolo, 3), "spd": 0, "acc": 0})
    partenza = leggi()["t"]
    inizio = time.time()
    prima, ferma_da = None, None
    rinforzo = False
    while time.time() - inizio < 6:
        t = leggi()["t"]
        if angolo == CHIUSA and not rinforzo and time.time() - inizio > 0.3 and abs(t - partenza) < 0.1:
            invia({"T": 106, "cmd": round(angolo, 3), "spd": 0, "acc": 0})   # comando solo pinza
            rinforzo = True
        if abs(t - angolo) < 0.05:
            break                                   # pinza arrivata
        mossa = abs(t - partenza) > 0.5            # si e' davvero mossa verso il comando
        if mossa and prima is not None and abs(t - prima) < 0.005:
            ferma_da = ferma_da or time.time()
            if time.time() - ferma_da > 0.6:
                break                               # ferma sull'oggetto
        else:
            ferma_da = None
        prima = t
        time.sleep(0.1)
    t_fermo = leggi()["t"]
    if angolo == CHIUSA and t_fermo < APERTA + 0.5:
        raise Stop(f"la pinza non si e' chiusa: e' ancora a {t_fermo:.2f} rad (aperta). "
                   "Non sollevo.")
    if angolo == CHIUSA and t_fermo < CHIUSA - 0.1:
        # ferma sull'oggetto: tengo la pinza appena oltre il contatto, non a 3.14
        PRESA["t"] = min(CHIUSA, t_fermo + STRETTA)
        invia({"T": 106, "cmd": round(PRESA["t"], 3), "spd": 0, "acc": 0})
        print(f"      oggetto in presa a {t_fermo:.2f} rad, tengo la pinza a {PRESA['t']:.2f} rad")
    elif angolo == CHIUSA:
        PRESA["t"] = CHIUSA
        print(f"      pinza chiusa a {t_fermo:.2f} rad (nessun oggetto)")
    else:
        print(f"      pinza aperta a {t_fermo:.2f} rad")
    print(f"      attendo {ATTESA_PINZA:.0f} s da fermo")
    time.sleep(ATTESA_PINZA)


# ---------------- Ciclo ----------------
def vai_quota_reale(x, y, z_obiettivo, t, tentativi=3):
    """Va in x y tenendo la quota REALE a z_obiettivo. Disteso e col peso il braccio cede:
    leggo quanto e' sceso e rialzo il comando della differenza, finche' la quota vera torna giusta."""
    z_cmd = z_obiettivo
    for _ in range(tentativi):
        st = vai(x, y, z_cmd, t, 80.0)
        errore = z_obiettivo - st["z"]
        if abs(errore) < 10:
            break
        z_cmd = min(z_cmd + errore, z_obiettivo + 80.0)
    print(f"      quota reale z={st['z']:.0f} (obiettivo {z_obiettivo:.0f}, comandata {z_cmd:.0f})")
    return st


def dolce(k):
    """Profilo con partenza e arrivo a velocita' nulla."""
    return k * k * (3 - 2 * k)


def traiettoria(punto, durata, t_pinza):
    """Movimento unico e continuo: punto(k) da' x, y, z per k da 0 a 1.
    Invia punti ravvicinati col comando diretto (T:1041), partenza e arrivo dolci,
    poi aspetta che la punta sia arrivata in pianta sull'ultimo punto."""
    inizio = time.time()
    while True:
        k = min(1.0, (time.time() - inizio) / durata)
        x, y, z = punto(dolce(k))
        invia({"T": 1041, "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
               "t": round(t_pinza, 3)}, timeout=5)
        if k >= 1.0:
            break
        time.sleep(DT)
    ULTIMO.update(x=x, y=y, z=z)
    fine = time.time() + 3
    while time.time() < fine:
        st = leggi()
        if math.hypot(st["x"] - x, st["y"] - y) < 10:
            return st
        time.sleep(0.05)
    controlla_riavvio(st)
    return st


def riposo():
    """Posizione di riposo: braccio dritto in verticale."""
    invia({"T": 100}, timeout=20)              # posizione iniziale del firmware
    fine = time.time() + 8
    while time.time() < fine:
        st = leggi()
        if st["z"] > 450:
            return
        time.sleep(0.2)
    # il comando di posizione iniziale non l'ha messo dritto: lo porto io in verticale
    st = leggi()
    a = math.atan2(st["y"], st["x"])
    x0, y0, z0 = st["x"], st["y"], st["z"]
    x1, y1, z1 = 44.0 * math.cos(a), 44.0 * math.sin(a), 500.0
    traiettoria(lambda k: (x0 + (x1 - x0) * k, y0 + (y1 - y0) * k, z0 + (z1 - z0) * k),
                2.0, APERTA)
    st = leggi()
    if st["z"] < 450:
        print(f"      riposo non confermato: braccio a z={st['z']:.0f}")


def ciclo(solo_presa=False):
    t0 = time.time()
    rot = math.radians(ROTAZIONE)
    xp, yp = R, 0.0                                   # presa: davanti al braccio
    xd, yd = R * math.cos(rot), R * math.sin(rot)     # posa: ruotato di ROTAZIONE
    z_su = Z_BASSO + SOLLEVA

    print("[1/6] Pinza aperta, vado sopra lo stelo")
    vai(xp, yp, Z_ALTO, APERTA)
    print("      scendo vicino allo stelo")
    vai(xp, yp, Z_BASSO, APERTA)

    print("[2/6] Chiudo la pinza (pick)")
    pinza(xp, yp, Z_BASSO, CHIUSA)
    if solo_presa:
        print(f"Presa fatta in {time.time() - t0:.1f} s")
        return
    tp = PRESA["t"]

    print("[3/6] Sollevo leggermente l'oggetto")
    vai(xp, yp, z_su, tp, CEDIMENTO)

    print(f"[4/6] Ruoto di {ROTAZIONE:.0f} gradi attorno alla base, pinza chiusa")
    traiettoria(lambda k: (R * math.cos(rot * k), R * math.sin(rot * k), z_su), T_RUOTA, tp)

    r_posa = min(R + AVANZA, R_MAX)
    xf, yf = r_posa * math.cos(rot), r_posa * math.sin(rot)
    # un solo movimento in avanti: compenso in anticipo il cedimento sotto il peso,
    # che cresce con la distanza, invece di correggere dopo con piccoli movimenti
    st = leggi()
    cede_ora = max(0.0, ULTIMO["z"] - st["z"])
    z_obiettivo = st["z"] + 20.0                      # quota reale di adesso + 2 cm
    z_cmd = z_obiettivo + cede_ora * r_posa / R
    print(f"[5/6] Avanzo di {(r_posa - R) / 10:.1f} cm, stesso angolo, quota reale voluta z={z_obiettivo:.0f}")
    z0 = ULTIMO["z"]
    st = traiettoria(lambda k: ((R + (r_posa - R) * k) * math.cos(rot),
                                (R + (r_posa - R) * k) * math.sin(rot),
                                z0 + (z_cmd - z0) * k), T_AVANZA, tp)
    print(f"      arrivato a z={st['z']:.0f}")

    print("[6/6] Apro la pinza alla quota attuale, senza riscendere (place)")
    zr = leggi()["z"]                 # altezza reale della pinza al rilascio
    invia({"T": 106, "cmd": APERTA, "spd": 0, "acc": 0})                     # apro
    invia({"T": 1041, "x": round(ULTIMO["x"], 1), "y": round(ULTIMO["y"], 1),
           "z": round(zr, 1), "t": APERTA}, timeout=5)                       # e tengo l'altezza reale:
    ULTIMO.update(z=zr)               # senza peso il braccio non scatta in su
    pinza(ULTIMO["x"], ULTIMO["y"], ULTIMO["z"], APERTA)                    # aspetto pinza aperta

    # giro al contrario di RITORNO gradi: SOLO la base, stessa distanza e stessa altezza
    a0 = rot
    a1 = rot - math.copysign(math.radians(RITORNO), rot)
    print(f"Giro al contrario di {RITORNO:.0f} gradi, solo la base")
    traiettoria(lambda k: (r_posa * math.cos(a0 + (a1 - a0) * k),
                           r_posa * math.sin(a0 + (a1 - a0) * k), zr),
                T_RUOTA * RITORNO / abs(ROTAZIONE), APERTA)

    print("Riposo: braccio dritto in verticale")
    riposo()
    print(f"Fatto in {time.time() - t0:.1f} s")


def prova_pinza():
    """Solo pinza, braccio fermo: chiude, legge per 3 s, riapre, legge per 3 s."""
    for nome, ang in (("CHIUDO", CHIUSA), ("APRO", APERTA)):
        print(f"{nome}: invio {{\"T\":106,\"cmd\":{ang},\"spd\":0,\"acc\":0}}")
        risposta = invia({"T": 106, "cmd": ang, "spd": 0, "acc": 0})
        print(f"  risposta del braccio: {risposta.strip()[:120]!r}")
        t0 = time.time()
        while time.time() - t0 < 3:
            print(f"  {time.time() - t0:4.1f} s   pinza letta = {leggi()['t']:.2f} rad")
            time.sleep(0.5)


if __name__ == "__main__":
    try:
        st = leggi()
        v = st.get("v")
        if v:
            print(f"Collegato a {IP}, alimentazione {v / 100 if v > 100 else v:.2f} V")
        # Il RoArm di fabbrica e' "follower" ESP-NOW: copia i giunti di qualunque altro
        # RoArm leader nei paraggi, pinza compresa, e sovrascrive i nostri comandi.
        invia({"T": 301, "mode": 0}, timeout=5)                                 # follower OFF
        invia({"T": 300, "mode": 0, "mac": "00:00:00:00:00:00"}, timeout=5)     # nessun leader accettato
        print("ESP-NOW disattivato: il braccio non copia piu' altri bracci")
        arg = sys.argv[1] if len(sys.argv) > 1 else ""
        if arg == "pinza":
            prova_pinza()
        else:
            ciclo(solo_presa=(arg == "presa"))
    except Stop as e:
        print(f"\nFERMO: {e}")
    except KeyboardInterrupt:
        print("\nInterrotto. Il braccio completa il movimento in corso.")
    except requests.exceptions.RequestException as e:
        print(f"Errore di comunicazione con {IP}: {e}")
