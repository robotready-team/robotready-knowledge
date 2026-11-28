# RobotReady

Project work finale – Executive Master in Technology and Innovation Management (EMTIM), Ed. XVIII – Bologna Business School.

RobotReady accompagna i clienti nell'adozione della robotica avanzata, dalla scelta del robot alla configurazione e integrazione nel processo, fino al post-vendita.

Questo repository raccoglie i moduli del dimostratore descritti nel capitolo 6 dell'elaborato, «La soluzione tecnica».

## Il dimostratore

Lo scenario è una manifattura leggera su più piani. Un robot mobile di servizio e un braccio robotico collaborano in un processo reale che comprende l'interazione con porta e ascensore. Un supervisore coordina i robot e fa da interfaccia verso l'esterno. Alfred aiuta il cliente a scegliere il robot più adatto.

## Struttura del repository

| Cartella | Contenuto |
|---|---|
| [Alfred](./Alfred) | Agente conversazionale del sistema di scelta del robot (chiamato anche sistema di raccomandazione). Dialoga in linguaggio naturale con il cliente e produce un capitolato preliminare da validare con i tecnici. |
| [Orchestratore](./Orchestratore) | Supervisore: comanda e supervisiona i robot e l'intelligenza artificiale, fa da interfaccia verso l'esterno e aggiunge funzioni che i robot non hanno. Gira sul PC industriale del sistema. |
| [KeenonT08](./KeenonT08) | Integrazione del robot mobile di servizio Keenon T8: missioni, navigazione su più piani, interazione con porta e ascensore. |
| [BraccioRobotico](./BraccioRobotico) | Integrazione del braccio robotico desktop Waveshare RoArm-M2 (4 gradi di libertà, controllo ESP32) e sua cooperazione con il robot mobile. |

## Assistente AI sui materiali

I contenuti di questo repository sono consultabili anche tramite lo spazio GitHub Copilot del progetto:
https://github.com/copilot/spaces/robotready-team/1

## Note

La documentazione dei produttori dei robot non è inclusa in questo repository
