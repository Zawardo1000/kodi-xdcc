<p align="center"><img src="plugin.video.xdcc/resources/icon.png" alt="Zawardo XDCC" width="240"></p>

# Addon Kodi per un server personale

`plugin.video.xdcc` è il client Kodi di un server personale: sfoglia novità e ricerche e guarda i video che il
server mette a disposizione, anche mentre li sta ancora preparando. Senza una chiave rilasciata dal server non fa
niente: ogni richiesta viene rifiutata.

## Installare

Una volta sola, il repository (poi Kodi aggiorna da solo l'addon):

1. Kodi → Impostazioni → Sistema → Add-on: attiva **Sorgenti sconosciute**.
2. Scarica [`repository.zawardo-1.0.2.zip`](https://raw.githubusercontent.com/Zawardo1000/kodi-xdcc/main/repo/repository.zawardo/repository.zawardo-1.0.2.zip) e copialo sul
   dispositivo (chiavetta, cartella condivisa, ...).
3. Kodi → Add-on → icona del pacchetto → **Installa da file zip** → lo zip.
4. **Installa da repository** → Repository zawardo → Add-on video → **Zawardo XDCC** → Installa.

## Collegare il server (una volta per dispositivo)

Nell'addon: **Collega a Telegram**. Compare un codice da mandare al bot del server con `/xdcc kodi CODICE`: l'addon
riceve la sua chiave da solo. Ogni Kodi ha la sua chiave, revocabile dal bot; il server ne conserva solo l'impronta.

Locandine e trame arrivano direttamente da TMDB, come nel Direct, con la chiave TMDB che il server dà al
collegamento con Telegram; restano un mese nella cartella dati dell'addon (un giorno quelle a cui manca trama,
locandina o trailer, o di titoli che TMDB non conosce ancora: di solito li aggiunge nei giorni dopo l'uscita). Nella finestra Informazioni (tenendo premuto OK) anche
trailer, cast, generi, regia e durata: su Android il trailer si apre nell'app YouTube o SmartTube (impostazioni),
altrove con l'addon YouTube di Kodi.

## Zawardo XDCC Direct (senza server)

`plugin.video.xdcc.direct` fa tutto da Kodi: legge le liste, si collega a IRC e guarda i file video singoli in
streaming dai bot, senza salvarli (in memoria solo qualche MB intorno al punto in cui si guarda). Si installa dallo
stesso repository (Add-on video → **Zawardo XDCC Direct**).

- Nelle impostazioni: indirizzo della pagina delle liste, server IRC (`indirizzo:porta`), canale e chiave TMDB. Chi è
  registrato sul bot del server li compila con **Compila da Telegram** (`/xdcc kodi CODICE`, come l'altro addon) e
  li riceve aggiornati da soli.
- Nome utente IRC: un nome a caso alla prima apertura, modificabile. Se è già preso, lo stesso nome con 3 lettere in
  fondo.
- Locandine e trame: direttamente da TMDB, con la chiave delle impostazioni (senza chiave, solo i nomi dei file).
  Restano nella cartella dati dell'addon come nell'altro addon: un mese, un giorno quelle incomplete.
- Finestra Informazioni (tenendo premuto OK): trailer (in italiano, se no in lingua originale), cast, generi,
  regia e durata. Su Android il trailer si apre nell'app YouTube o SmartTube (impostazioni → Schede), altrove
  con l'addon YouTube di Kodi.
- Con i bot: una richiesta alla volta, almeno 3 secondi tra una e l'altra; i salti ravvicinati diventano una
  richiesta sola. In pausa per più di 90 secondi il trasferimento si chiude e libera il posto del bot.
- Nel menu, **Connessione IRC** dice se si è collegati e nel canale (o l'ultimo problema: espulsi, rifiutati,
  connessione morta); selezionata, verifica davvero (server, canale, risposta del server). Una connessione morta
  in silenzio (per esempio se cambia l'IP di casa) viene riconosciuta e rifatta da sola.
- **Z-videoteca**: tenendo premuto OK su un film o una serie (o un suo episodio) → «Aggiungi alla Z-videoteca».
  Ogni Kodi ha la sua (un file nella cartella dati dell'addon). Le serie si aggiornano da sole (aprendole si cerca);
  i film hanno lo stesso indirizzo delle novità, quindi punto di ripresa e "visto" sono gli stessi. In cima
  **Continua a guardare**: i video della videoteca lasciati a metà, dai punti di ripresa di Kodi; togliendo un film
  o una serie dalla videoteca spariscono anche da lì. Se il file di un film salvato non c'è più nei bot, al play si
  sceglie un'altra versione dello stesso film, che da lì in poi prende il suo posto.

## Zawardo AceStream (Android, Linux, Windows)

`plugin.video.zawardo-acestream` guarda gli stream Ace Stream col motore open source
[Outpace](https://github.com/outpace-stream/outpace-engine) (AGPL-3.0), senza app esterne.
- **Motore dentro Kodi:** l'addon scarica da GitHub il motore per il sistema e il processore, ne verifica l'impronta
  e lo avvia solo quando si guarda, spegnendolo 30 secondi dopo la fine (impostazione).
  - Android: nella cartella interna di Kodi, avviato col linker di sistema (da Android 10 non si possono eseguire i
    file delle app, ma sì caricarli come codice). Fino ad Android 9 il linker non avvia programmi, ma i file si possono
    eseguire: lì il motore parte direttamente (provato su un box Amlogic S905X con Android 6 e Kodi 21.2).
  - Linux (anche LibreELEC/CoreELEC) e Windows: nella cartella dati dell'addon, avviato direttamente (su Windows
    senza finestra). Al primo avvio Windows può chiedere il permesso del firewall per le connessioni del motore.
- **Aggiornamenti:** a ogni avvio di Kodi (se l'ultimo controllo ha più di un'ora) e ogni 6 ore, a motore spento; la
  versione nuova si prova prima di usarla. Un motore compilato a mano si prova con un comando nascosto
  (`?azione=motore_file&file=...&versione=1.5.0-main`); «Aggiorna il motore» rimette la release.
- **Partenza:** il motore parte circa 30 secondi dietro la diretta e raccoglie quella riserva prima di passare il
  video a Kodi, ma al più per 8 secondi dal primo dato: il resto arriva mentre si guarda.
- **All'accensione di Kodi:** nelle impostazioni (Avvio) si può far aprire da solo l'addon su una pagina: menu,
  Preferiti, Cronologia, Live soccer o Preferiti da Telegram. Solo quando Kodi parte davvero, dalla schermata
  principale e senza video; Indietro torna alla schermata principale.
- **Schermata del lettore:** aprendola (quella con lo stop) compare in alto a destra un riquadro in tempo reale:
  quanto video ha pronto Kodi (100% = circa 8 secondi; 0% = video fermo), da quanti secondi il motore non gli manda
  dati, velocità, quanto si è dietro i peer, peer attivi e cambiati, quanto si manda ai peer. Sotto, il grafico degli
  ultimi 30 secondi, una colonna al secondo: l'altezza è quanto arriva rispetto alla diretta (0-200%, media di 10 s:
  sopra la riga del 100% si accumula, sotto si perde), il colore quanto video ha pronto Kodi in quel secondo, e una
  fascia rossa dietro la colonna dice che il video era fermo; «Video fermo: Kodi aspetta i dati» compare in fondo
  nell'istante del blocco.
- **Manda ai peer:** come il motore originale, il motore manda i pezzi che ha anche ai peer da cui scarica (Outpace
  1.5.0); sui canali pieni sono centinaia di kB/s, quindi su una connessione a consumo si spegne nelle impostazioni.
- **Porta sul router (UPnP / NAT-PMP):** spenta di serie. Per chi ha UPnP acceso sul router: il motore chiede di aprire
  la sua porta P2P (TCP 8631), si collegano anche i peer che non si potrebbero raggiungere e il motore può scaricare
  anche da loro (OUTPACE_ENABLE_PORT_MAPPING + OUTPACE_ADOPT_INBOUND). La porta si chiude quando il motore si spegne.
  Provato sulla Xiaomi con un router Asus (WAN → Connessione a Internet → UPnP): porta aperta subito, «raggiungibile»
  dopo 2 minuti con 50 peer in entrata; si manda molto di più (circa 1 Mbit/s su Sky Sports).
- **Peer:** 16 insieme (impostazione, fino a 32; Outpace da solo ne usa 4).
- **Canale chiuso da solo:** se Kodi resta 20 secondi senza dati chiude lo stream (prova a riprenderlo dal punto in
  cui era, e su una diretta non si può). Un canale partito che si chiude così, senza lo stop, si riapre subito con la
  sua riserva, al massimo 3 volte in 10 minuti.
- **Audio:** durante i canali Kodi decodifica lui l'audio, senza passthrough: in passthrough, per rimettere a posto
  la sincronia, fermava l'audio per un attimo più volte di fila (microblocchi per i primi 15-30 secondi). Si tocca
  solo il passthrough (i canali audio di Kodi restano quelli scelti). Torna com'era appena non si guarda più un
  canale, all'uscita da Kodi e a ogni suo avvio finché Kodi non l'ha salvato nel suo file: Kodi cambia le
  impostazioni solo in memoria, e se lo chiude Android al riavvio riprende quelle salvate.
- **Fine visione:** la diretta si chiude anche nel motore, così riaprendo il canale si riparte con i 30 secondi di
  riserva (il motore, da solo, la terrebbe aperta 30 secondi e la ridarebbe senza riserva).
- **Menu:** preferiti (tenendo premuto OK: rinomina, sposta su/giù/in cima, togli), cronologia (col nome che dà il motore) e «Importa link»: da un file (pagina HTML, lista M3U,
  testo; per esempio mandato alla TV con LocalSend) legge i link `acestream://` col loro nome e fa scegliere quali
  mettere nei preferiti. Scrivere un ID a mano serve solo per le prove.
- **Preferiti da Telegram:** una lista condivisa che gli amministratori del bot LVI caricano mandandogli il file
  (HTML, M3U, testo o JSON) con la didascalia `/xdcc ace`. L'addon, collegato a Telegram come gli altri
  («Collega a Telegram», poi `/xdcc kodi CODICE`), la rilegge al massimo una volta l'ora o con «Aggiorna»; dalla
  lista si guarda e si copia un canale nei propri preferiti.
- **Live soccer:** le partite di oggi di Serie A, Liga, Premier League, Bundesliga, Ligue 1, Champions League ed
  Europa League da [LiveTV](https://livetv.sx) (le pagine «Video Broadcasts» delle competizioni; l'indirizzo del
  sito è nelle impostazioni, perché ogni tanto cambia). Aprendo una partita si leggono dalla sua pagina i soli link
  Ace Stream, con lingua, bitrate e voto del sito: compaiono poco prima dell'inizio. Un link si guarda come un
  preferito e, tenendo premuto OK, si aggiunge ai preferiti; nella cronologia va col nome che il canale ha già
  (preferiti o cronologia), se no con quello del motore. L'indirizzo di LiveTV lo chiede al DNS cifrato di Quad9
  (DNS-over-TLS, 9.9.9.9 porta 853) e non a quello del provider, che può bloccarlo; se Quad9 non risponde usa
  quello normale (impostazione).
- **Da altri addon:** `plugin://plugin.video.zawardo-acestream/?azione=guarda&id=ID`, oppure nella forma di Horus
  `?action=play&id=ID`.

## HW Decode Fix (TV con decoder MStar/MediaTek)

`service.hwfix` fa partire in hardware i video che il decoder della TV rifiuta (es. Xiaomi Mi TV): la firma DivX
nei dati utente MPEG-4 e l'SPS H.264 con un tempo assurdo nel VUI. Un proxy locale (solo su 127.0.0.1) corregge i
byte al volo, senza ricodificare e senza cambiare le posizioni nel file, quindi i salti funzionano. Si aggancia da
solo a s4me (rimette l'aggancio quando s4me si aggiorna). Se un video (anche dalla libreria o da altri addon) fa
morire il decoder hardware, lo riapre da solo passando dal proxy, sempre in hardware; solo se non basta passa al
software, e a fine riproduzione (o al riavvio di Kodi) rimette l'hardware. Si installa dallo stesso repository
(Add-on di servizio → **HW Decode Fix**).

Le correzioni (`resources/lib/hwfix_patcher.py`) sono le stesse che il server applica ai file scaricati
(`hwfix_patcher.py` nel repo del bot): i due file vanno tenuti uguali.

## Sviluppo

- `plugin.video.xdcc/main.py`: menu, liste, attesa, riproduzione, collegamento.
- `plugin.video.xdcc/resources/lib/api.py`: client dell'API del server (solo libreria standard).
- `plugin.video.xdcc.direct/`: `main.py` (menu, uguale all'altro) e `service.py`, che avvia il servizio in
  `resources/lib/`: `core.py` (liste, impostazioni, API locale), `irc.py`, `stream.py` (richieste ai bot e streaming
  in RAM), `web.py` (server locale su 127.0.0.1 per il player), `lists.py`, `cards.py`.
- `repository.zawardo/`: l'addon repository; `repo/`: la cartella pubblicata (la prepara `python build.py`).
- Nuova versione: alza `version` in `addon.xml`, `python build.py`, commit e push. In `repo/` resta solo l'ultima
  versione di ogni addon: `build.py` toglie le altre.
- Test senza Kodi (finto Kodi in `tests/fake_kodi.py`; per Direct anche una finta rete IRC con bot XDCC in
  `tests_direct/fake_irc.py`), con il Python di Kodi 21 (3.11):

  ```
  docker run --rm -v "C:/Workspace/irc:/src:ro" -w /src python:3.11-slim sh -c "pip install -q pytest && for d in tests tests_direct tests_acestream; do python -m pytest -q -p no:cacheprovider $d || exit 1; done"
  ```
  Ogni cartella in un processo suo (ognuna importa il suo `main.py`). Per Kodi 22 lo stesso con `python:3.14-slim`.
- Kodi 21 "Omega" (Python 3.11) e 22 "Piers" (Python 3.14) (API Python 3.0.1); per Kodi 19 c'è il ripiego su `setInfo`.
