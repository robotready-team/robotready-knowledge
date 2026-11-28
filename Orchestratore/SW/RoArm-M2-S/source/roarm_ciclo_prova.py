"""
RoArm-M2-S, ciclo pick&place di prova, SENZA oggetto. Dura circa 8 s.

Movimento:
  posizione di partenza -> sopra il punto di presa (busto 0 gradi, 35 cm)
  -> discesa -> chiusura pinza -> salita
  -> rotazione del busto di 90 gradi attorno all'asse z
  -> discesa -> apertura pinza -> salita -> ritorno alla posizione di partenza

Ogni tratto e' una sequenza di punti mandati in rapida successione (T:1041),
con partenza e arrivo dolci. Alla fine di ogni tratto lo script aspetta che il
braccio sia arrivato davvero. La pinza si chiude solo a braccio fermo nel punto
basso, e il braccio riparte solo quando la pinza e' chiusa del tutto.

Requisito:  pip install requests   (PC e braccio sulla stessa rete Wi-Fi)
Avvio:      python roarm_ciclo_prova.py
Stop:       Ctrl+C. Arresto vero = interruttore di alimentazione sul braccio.

Prima di lanciarlo: braccio fissato al tavolo, zona libera davanti e a sinistra.
"""
import json
import math
import time
import requests

IP = "127.0.0.1:5000"

# ---------------- Geometria ----------------
CICLI = 1               # quante volte ripetere il ciclo
R_PUNTA = 340.0         # mm dall'asse del busto (lo stelo del piedino stara' a 350)
ANGOLO_PICK = 0.0       # gradi, busto in presa
ANGOLO_PLACE = 90.0     # gradi, busto in posa (+90 sinistra, -90 destra)
Z_TAVOLO = -126.0       # mm, quota stimata del tavolo (z=0 = asse della spalla)
H_PUNTA = 50.0          # mm, quota della punta sopra il tavolo nel punto basso.
                        # Se la pinza arriva troppo vicina al tavolo, alzala
DZ_SALITA = 60.0        # mm, quanto sale sopra il punto basso

# ---------------- Tempi dei tratti, in secondi ----------------
T_AVVICINA = 1.0        # partenza -> sopra il punto di presa
T_SCENDI = 0.7          # discesa e salita
T_RUOTA = 1.4           # rotazione del busto di 90 gradi
T_RITORNO = 1.2         # posa -> posizione di partenza
T_FERMO = 0.3           # s di sosta a pinza chiusa o aperta, prima di ripartire
DT = 0.03               # s, intervallo tra due punti
TOLL_MM = 6.0           # mm, tolleranza di arrivo
TOLL_PINZA = 0.08       # rad, tolleranza di arrivo della pinza

APERTA = 1.2            # rad, pinza aperta
CHIUSA = 3.14           # rad, pinza chiusa

S = requests.Session()
POSA = {}               # ultima posa comandata: x, y, z, t


def invia(cmd, timeout=5):
    payload = json.dumps(cmd, separators=(",", ":"))
    return S.get(f"http://{IP}/js", params={"json": payload}, timeout=timeout).text


def leggi():
    testo = invia({"T": 105})
    return json.loads(testo[testo.find("{"): testo.rfind("}") + 1])


def punto_diretto(x, y, z, t):
    invia({"T": 1041, "x": round(x, 1), "y": round(y, 1), "z": round(z, 1), "t": round(t, 3)})
    POSA.update(x=x, y=y, z=z, t=t)


def dolce(s):
    """Profilo con partenza e arrivo a velocita' nulla."""
    return s * s * (3 - 2 * s)


def tratto(durata, fine, arco=False):
    """Porta la punta dalla posa attuale a 'fine' (x, y, z, t) in 'durata' secondi.

    Con arco=True interpola angolo del busto e raggio invece di x e y: la punta
    gira attorno all'asse z e spalla e gomito restano fermi.
    """
    x0, y0, z0, t0p = POSA["x"], POSA["y"], POSA["z"], POSA["t"]
    x1, y1, z1, t1p = fine
    a0, a1 = math.atan2(y0, x0), math.atan2(y1, x1)
    r0, r1 = math.hypot(x0, y0), math.hypot(x1, y1)
    inizio = time.time()
    while True:
        s = min(1.0, (time.time() - inizio) / durata)
        k = dolce(s)
        if arco:
            a, r = a0 + (a1 - a0) * k, r0 + (r1 - r0) * k
            x, y = r * math.cos(a), r * math.sin(a)
        else:
            x, y = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        punto_diretto(x, y, z0 + (z1 - z0) * k, t0p + (t1p - t0p) * k)
        if s >= 1.0:
            break
        time.sleep(DT)
    attendi_arrivo(x1, y1, z1)


def attendi_arrivo(x, y, z, timeout=1.5):
    """Aspetta che la punta sia davvero arrivata prima di passare al tratto dopo."""
    inizio = time.time()
    while time.time() - inizio < timeout:
        st = leggi()
        if abs(st["x"] - x) < TOLL_MM and abs(st["y"] - y) < TOLL_MM and abs(st["z"] - z) < TOLL_MM:
            return
        time.sleep(0.03)
    print(f"      arrivo non preciso (x={st['x']:.0f} y={st['y']:.0f} z={st['z']:.0f}), continuo")


def pinza(angolo, timeout=2.0):
    """Muove la pinza e aspetta che abbia finito: arrivata all'angolo, o ferma su un oggetto."""
    invia({"T": 106, "cmd": angolo, "spd": 0, "acc": 0})
    POSA["t"] = angolo
    inizio = time.time()
    precedente, fermo_da = None, None
    while time.time() - inizio < timeout:
        t = leggi()["t"]
        if abs(t - angolo) < TOLL_PINZA:
            break
        if precedente is not None and abs(t - precedente) < 0.005:
            fermo_da = fermo_da or time.time()
            if time.time() - fermo_da > 0.25 and time.time() - inizio > 0.4:
                break
        else:
            fermo_da = None
        precedente = t
        time.sleep(0.03)
    time.sleep(T_FERMO)


def xy(gradi):
    a = math.radians(gradi)
    return R_PUNTA * math.cos(a), R_PUNTA * math.sin(a)


def ciclo(partenza):
    zb = Z_TAVOLO + H_PUNTA
    za = zb + DZ_SALITA
    xp, yp = xy(ANGOLO_PICK)
    xd, yd = xy(ANGOLO_PLACE)
    passi = [
        ("Sopra il punto di presa, pinza aperta", lambda: tratto(T_AVVICINA, (xp, yp, za, APERTA))),
        ("Scendo",                                lambda: tratto(T_SCENDI, (xp, yp, zb, APERTA))),
        ("Chiudo la pinza",                       lambda: pinza(CHIUSA)),
        ("Salgo",                                 lambda: tratto(T_SCENDI, (xp, yp, za, CHIUSA))),
        (f"Ruoto il busto di {ANGOLO_PLACE - ANGOLO_PICK:.0f} gradi attorno a z",
                                                  lambda: tratto(T_RUOTA, (xd, yd, za, CHIUSA), arco=True)),
        ("Scendo",                                lambda: tratto(T_SCENDI, (xd, yd, zb + 2, CHIUSA))),
        ("Apro la pinza",                         lambda: pinza(APERTA)),
        ("Salgo",                                 lambda: tratto(T_SCENDI, (xd, yd, za, APERTA))),
        ("Torno alla partenza",                   lambda: tratto(T_RITORNO, partenza)),
    ]
    for n, (descr, azione) in enumerate(passi, 1):
        print(f"[{n}] {descr}")
        azione()


def main():
    st = leggi()
    v = st.get("v")
    if v:
        print(f"Collegato a {IP}, alimentazione {v / 100 if v > 100 else v:.2f} V")
    partenza = (st["x"], st["y"], st["z"], st["t"])
    POSA.update(x=st["x"], y=st["y"], z=st["z"], t=st["t"])
    for c in range(1, CICLI + 1):
        t0 = time.time()
        print(f"--- Ciclo {c}/{CICLI} ---")
        ciclo(partenza)
        print(f"    durata {time.time() - t0:.1f} s")
    invia({"T": 106, "cmd": partenza[3], "spd": 0, "acc": 0})


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrotto. Il braccio completa il movimento in corso.")
    except requests.exceptions.RequestException as e:
        print(f"Errore di comunicazione con {IP}: {e}")
