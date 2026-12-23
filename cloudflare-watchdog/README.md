# Sardegna MeteoLive — sorveglianza esterna gratuita

Questo Cloudflare Worker affianca i workflow GitHub Actions di `matteotidili/sardegna-meteolive-data`. Non modifica i dati, i collector o la webapp e non interroga direttamente le API meteorologiche.

## Funzionamento

- Cloudflare controlla ogni cinque minuti se `monitor-station-health.yml` è terminato o è ancora in coda. Avvia un monitor se sono trascorsi almeno quattro minuti dal precedente avvio e nessuna esecuzione è in corso o in coda. Il workflow GitHub programmato ogni 10 minuti resta un percorso di riserva.
- Il Worker interroga solo il registro esecuzioni GitHub e avvia il monitor con `workflow_dispatch`; non scarica o elabora i dataset delle stazioni. Il monitor Python legge i JSON già pubblicati.
- Le soglie di recupero sono differenziate: 9 minuti per MeteoHub e Aeronautica, 4 per Ecowitt e le stazioni locali (per assorbire la latenza entro il ciclo di cinque minuti) e 14 per CEDOC. Il monitor Python avvia i collector separatamente, verifica le esecuzioni recenti e rispetta i lock; i collector mantengono le proprie soglie minime.
- MeteoHub resta limitata a un controllo ogni 10 minuti dal collector: al massimo 6 estrazioni/ora, contro il valore predefinito documentato di 10/ora. DPCN e MNW continuano a usare una sola estrazione condivisa.
- Il monitor Python sorveglia anche `data/local_stations.json` (workflow `update-local-stations.yml`, che include MeteoProject) e `data/cedoc.json` (workflow `update-cedoc.yml`). Per separare ritardo del collettore e ritardo della sorgente usa l'orario di acquisizione e quello effettivo delle osservazioni.
- MNW **non** ha una propria acquisizione programmata: il monitor valuta l'aggiornamento condiviso DPCN/MNW e avvia un solo `update-meteohub.yml` se necessario. La raccolta mantiene gli orari delle misure originali e non duplica la quota.
- Se il controllo è recente ma l'osservazione è vecchia, registra `source_delayed` e non forza interrogazioni ravvicinate. Il monitor Python pubblica nel riepilogo Actions, per rete, conteggio delle osservazioni, quelle entro la soglia configurata, età mediana e 95° percentile, ultimo controllo e ritardo osservato. Il Worker non ricalcola i dataset.
- I controlli già presenti su GitHub restano attivi come riserva. Non viene riattivata Weather Underground.

## Deployment e credenziali

Il Worker resta separato da `sardegna-meteolive-arome` e non usa D1 o KV: i dataset JSON GitHub sono già la sorgente condivisa e il fallback. Il carico previsto è 288 controlli Worker al giorno, ciascuno con una lettura GitHub; al massimo aggiunge una richiesta di dispatch quando il monitor non è attivo. Sono al massimo 2 subrequest per invocazione, contro il limite Workers Free di 50, e circa 24 chiamate GitHub/ora incluse le invocazioni di monitor. Non vengono creati servizi o risorse a pagamento.

**Mai incollare token o password nel repository, nelle issue o in chat.** Il token Cloudflare già usato per `sardegna-meteolive-arome` non va modificato né riutilizzato: serve un token separato per distribuire questo Worker.

1. In Cloudflare crea un token distinto, per il solo account corretto, con il template **Edit Cloudflare Workers**; limita il permesso alla risorsa `sardegna-meteolive-watchdog` se la schermata permette la selezione del singolo Worker. Non concedere permessi D1, KV, DNS, Billing o zone.
2. Nel repository GitHub aggiungi il token come secret `CLOUDFLARE_STATIONS_API_TOKEN`. Riutilizza la variabile già presente `CLOUDFLARE_ACCOUNT_ID`; non cambiare `CLOUDFLARE_API_TOKEN`.
3. Avvia il workflow manuale **Deploy station watchdog**. Questo deploya il sorgente versionato in `cloudflare-watchdog/` sul Worker già separato da AROME e conserva il secret runtime `GITHUB_ACTIONS_TOKEN`.
4. Verifica in Cloudflare **Settings → Triggers** il cron `* * * * *`; nei log del Worker gli esiti `monitor_pending`, `monitor_recent`, `monitor_dispatched` o `error`; nel riepilogo Actions consulta freschezza e metriche per rete.

Il token API GitHub `GITHUB_ACTIONS_TOKEN` già configurato nel Worker resta necessario per leggere i dataset e avviare i workflow. **Il codice su GitHub non modifica da solo il Worker già distribuito**: il nuovo workflow di deploy richiede il secret Cloudflare dedicato descritto sopra.

## Test e limiti

Con Node.js: `npm test`. Il test non interroga i servizi esterni.

Un controllo esterno riduce i buchi del cron GitHub, ma l'esecuzione dei workflow resta soggetta ai tempi di GitHub Actions. Le soglie sono obiettivi di recupero e non promesse di acquisizione: non accelerano la pubblicazione delle osservazioni all'origine. Verificare la continuità per 24–48 ore e sorvegliare la scadenza del token GitHub.

Cloudflare Workers Free, nei limiti indicati, non comporta canone aggiuntivo. Verificare i limiti correnti e gli eventuali altri utilizzi dell'account Cloudflare.

## Runtime e aggiornamenti

Il codice distribuito è `cloudflare-watchdog/src/worker.js`. Dopo aver configurato il token Cloudflare dedicato, usare **Actions → Deploy station watchdog → Run workflow** per aggiornare il Worker. Il deploy parte anche dal ramo main quando cambia il codice del Worker. Il secret runtime `GITHUB_ACTIONS_TOKEN` resta su Cloudflare.
