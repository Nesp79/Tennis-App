import json
import os
import random
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, Literal, Optional

import psycopg
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

# ... (mantieni DATABASE_URL, SQLITE_PATH, CategoriaATP, SuperficieCampo, PUNTI_ATP_PER_CATEGORIA,
#      CREATE_CAMPIONATI_*, CREATE_PARTITE_*, CREATE_GIOCATORI_* e helper DB invariati)

CREATE_TORNEI_PG = """
CREATE TABLE IF NOT EXISTS tornei (
    id SERIAL PRIMARY KEY,
    campionato_id INTEGER,
    nome TEXT NOT NULL,
    categoria_atp TEXT NOT NULL DEFAULT 'Grand Slam — US Open',
    superficie TEXT NOT NULL DEFAULT 'Cemento',
    formato TEXT NOT NULL DEFAULT 'quarti',
    stato TEXT NOT NULL DEFAULT 'in_corso',
    data_creazione TEXT NOT NULL,
    bracket_json TEXT NOT NULL,
    punti_assegnati INTEGER NOT NULL DEFAULT 0
);
"""

CREATE_TORNEI_SQLITE = """
CREATE TABLE IF NOT EXISTS tornei (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campionato_id INTEGER,
    nome TEXT NOT NULL,
    categoria_atp TEXT NOT NULL DEFAULT 'Grand Slam — US Open',
    superficie TEXT NOT NULL DEFAULT 'Cemento',
    formato TEXT NOT NULL DEFAULT 'quarti',
    stato TEXT NOT NULL DEFAULT 'in_corso',
    data_creazione TEXT NOT NULL,
    bracket_json TEXT NOT NULL,
    punti_assegnati INTEGER NOT NULL DEFAULT 0
);
"""

FORMATO_DIM = {"ottavi": 16, "quarti": 8, "semifinali": 4}

# Punti a scalare stile Slam (moltiplicatore rispetto ai punti base della categoria)
MOLTIPLICATORI_TORNEO = {
    "vincitore": 1.0,
    "finalista": 0.6,
    "semifinale": 0.36,
    "quarti": 0.18,
    "ottavi": 0.09,
}


class TorneoPartecipante(BaseModel):
    nome: str
    in_anagrafica: bool = True
    seed_punti: int = 0


class TorneoCreate(BaseModel):
    campionato_id: Optional[int] = None
    nome: str = Field(..., min_length=1, max_length=120)
    categoria_atp: CategoriaATP = "Grand Slam — US Open"
    superficie: SuperficieCampo = "Cemento"
    formato: Literal["ottavi", "quarti", "semifinali"] = "quarti"
    giocatori: list[str] = Field(..., min_length=2)


class TorneoMatchUpdate(BaseModel):
    turno_index: int = Field(..., ge=0)
    match_index: int = Field(..., ge=0)
    vincitore: str = Field(..., min_length=1)
    punteggio: Optional[str] = Field(default=None, max_length=80)


def _calcola_punti_torneo_mappa(categoria_atp: str, formato: str) -> dict[str, int]:
    punti_base, _ = PUNTI_ATP_PER_CATEGORIA.get(categoria_atp, (2000, 1200))
    # Scala in modo che il vincitore riceva esattamente i punti pieni della categoria
    scala = punti_base / 2000.0 if categoria_atp.startswith("Grand Slam") else 1.0
    if not categoria_atp.startswith("Grand Slam"):
        punti_base = PUNTI_ATP_PER_CATEGORIA[categoria_atp][0]
        return {
            "vincitore": punti_base,
            "finalista": round(punti_base * 0.6),
            "semifinale": round(punti_base * 0.36),
            "quarti": round(punti_base * 0.18),
            "ottavi": round(punti_base * 0.09),
        }
    return {
        "vincitore": punti_base,
        "finalista": round(punti_base * 0.6),
        "semifinale": round(punti_base * 0.36),
        "quarti": round(punti_base * 0.18),
        "ottavi": round(punti_base * 0.09),
    }


def _costruisci_bracket(giocatori_ordinati: list[dict[str, Any]], dim: int) -> list[list[dict[str, Any]]]:
    """
    Posiziona seed #1 in alto (slot 0) e seed #2 in fondo (slot dim-1)
    per tenerli il più lontano possibile; mescola casualmente gli altri.
    """
    slots: list[Optional[dict[str, Any]]] = [None] * dim
    pool = list(giocatori_ordinati)

    seed1 = pool[0] if len(pool) >= 1 else None
    seed2 = pool[1] if len(pool) >= 2 else None
    resto = pool[2:]
    random.shuffle(resto)

    if seed1:
        slots[0] = seed1
    if seed2:
        slots[dim - 1] = seed2

    # Riempie gli altri slot in modo bilanciato tra lato sinistro e destro
    idx_resto = 0
    ordine_slot = [i for i in range(1, dim - 1)]
    random.shuffle(ordine_slot)
    for s in ordine_slot:
        if idx_resto < len(resto):
            slots[s] = resto[idx_resto]
            idx_resto += 1

    turni: list[list[dict[str, Any]]] = []
    num_match_r1 = dim // 2
    r1: list[dict[str, Any]] = []
    for m in range(num_match_r1):
        ga = slots[2 * m]
        gb = slots[2 * m + 1]
        nome_a = ga["nome"] if ga else None
        nome_b = gb["nome"] if gb else None
        vincitore = None
        completato = False
        if nome_a and not nome_b:
            vincitore = nome_a
            completato = True
        elif nome_b and not nome_a:
            vincitore = nome_b
            completato = True
        r1.append({
            "id": f"r0-m{m}",
            "giocatore_a": nome_a,
            "giocatore_b": nome_b,
            "seed_a": ga["seed"] if ga else None,
            "seed_b": gb["seed"] if gb else None,
            "punteggio": "BYE" if completato else "",
            "vincitore": vincitore,
            "completato": completato,
        })
    turni.append(r1)

    cur_matches = num_match_r1 // 2
    turno_idx = 1
    while cur_matches >= 1:
        turno = []
        prev = turni[-1]
        for m in range(cur_matches):
            src_a = prev[2 * m]
            src_b = prev[2 * m + 1]
            ga = src_a["vincitore"] if src_a["completato"] else None
            gb = src_b["vincitore"] if src_b["completato"] else None
            turno.append({
                "id": f"r{turno_idx}-m{m}",
                "giocatore_a": ga,
                "giocatore_b": gb,
                "seed_a": None,
                "seed_b": None,
                "punteggio": "",
                "vincitore": None,
                "completato": False,
            })
        turni.append(turno)
        cur_matches //= 2
        turno_idx += 1

    return turni


def _assegna_punti_torneo_a_partite(cur, torneo_row: dict, turni: list[list[dict[str, Any]]]):
    """Registra partite sintetiche/riepilogative o assegna punti ATP scalati in `partite` (evitando duplicati)."""
    campionato_id = torneo_row["campionato_id"]
    data_torneo = torneo_row["data_creazione"]
    categoria = torneo_row["categoria_atp"]
    superficie = torneo_row["superficie"]
    formato = torneo_row["formato"]
    scala_punti = _calcola_punti_torneo_mappa(categoria, formato)

    # Mappa ultimo turno raggiunto da ciascun giocatore
    ultimo_turno: dict[str, int] = {}
    for t_idx, turno in enumerate(turni):
        for m in turno:
            for g in (m["giocatore_a"], m["giocatore_b"]):
                if g:
                    ultimo_turno[g] = max(ultimo_turno.get(g, -1), t_idx)

    campione = turni[-1][0]["vincitore"]
    finalista = None
    m_finale = turni[-1][0]
    if campione:
        finalista = m_finale["giocatore_b"] if m_finale["giocatore_a"] == campione else m_finale["giocatore_a"]

    # Rimuove eventuali righe di punti torneo precedenti per ricalcolo pulito
    tag_nota = f"[TORNEO:{torneo_row['id']}]"
    cur.execute(_sql("DELETE FROM partite WHERE giocatore_a = %s OR giocatore_b = %s"), (tag_nota, tag_nota))

    # Calcola punti per giocatore in base al piazzamento
    punti_giocatore: dict[str, int] = {}
    total_turni = len(turni)
    for g, t_raggiunto in ultimo_turno.items():
        if g == campione:
            punti_giocatore[g] = scala_punti["vincitore"]
        elif g == finalista:
            punti_giocatore[g] = scala_punti["finalista"]
        elif t_raggiunto == total_turni - 2:
            punti_giocatore[g] = scala_punti["semifinale"]
        elif t_raggiunto == total_turni - 3:
            punti_giocatore[g] = scala_punti["quarti"]
        else:
            punti_giocatore[g] = scala_punti["ottavi"]

    # Salva una riga "Partita" per ciascun match completato del tabellone (con punti ATP del torneo sulla finale)
    for t_idx, turno in enumerate(turni):
        is_finale = (t_idx == total_turni - 1)
        for m in turno:
            if not m["completato"] or not m["vincitore"]:
                continue
            ga = m["giocatore_a"]
            gb = m["giocatore_b"]
            if not ga or not gb:
                continue
            vinc = m["vincitore"]
            if is_finale:
                pa = punti_giocatore.get(ga, 0)
                pb = punti_giocatore.get(gb, 0)
            else:
                pa = 0
                pb = 0
            cur.execute(
                _sql(
                    """
                    INSERT INTO partite (
                        campionato_id, data_partita, giocatore_a, giocatore_b,
                        categoria_atp, superficie, max_set,
                        set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                        vincitore, punti_a, punti_b
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 1, 1, 0, NULL, NULL, NULL, NULL, %s, %s, %s)
                    """
                ),
                (
                    campionato_id,
                    data_torneo,
                    ga,
                    gb,
                    f"Torneo — {torneo_row['nome']}",
                    superficie,
                    vinc,
                    pa,
                    pb,
                ),
            )
    return punti_giocatore


@app.get("/api/tornei")
def lista_tornei(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(
                    _sql("SELECT * FROM tornei WHERE campionato_id = %s ORDER BY id DESC"),
                    (campionato_id,),
                )
            else:
                cur.execute("SELECT * FROM tornei ORDER BY id DESC")
            righe = [dict(r) for r in cur.fetchall()]
    for r in righe:
        r["bracket"] = json.loads(r["bracket_json"])
    return righe


@app.post("/api/tornei", status_code=status.HTTP_201_CREATED)
def crea_torneo(payload: TorneoCreate):
    dim = FORMATO_DIM[payload.formato]
    nomi_puliti = []
    visti = set()
    for n in payload.giocatori:
        s = (n or "").strip()
        if s and s.lower() not in visti:
            visti.add(s.lower())
            nomi_puliti.append(s)

    if len(nomi_puliti) < 2:
        raise HTTPException(status_code=400, detail="Seleziona almeno 2 giocatori.")
    if len(nomi_puliti) > dim:
        raise HTTPException(
            status_code=400,
            detail=f"Per il formato {payload.formato} puoi inserire al massimo {dim} giocatori.",
        )

    with get_connection() as conn:
        with conn.cursor() as cur:
            campionato_id = _risolvi_campionato_id(cur, payload.campionato_id)

            # Recupera punti classifica del campionato (e fallback globale) per il seeding
            cur.execute(
                _sql("SELECT * FROM partite WHERE campionato_id = %s"),
                (campionato_id,),
            )
            righe_camp = [dict(r) for r in cur.fetchall()]
            stats_camp = calcola_statistiche_partite(righe_camp)

            cur.execute("SELECT * FROM partite")
            stats_glob = calcola_statistiche_partite([dict(r) for r in cur.fetchall()])

            # Ordina i partecipanti per punti classifica decrescenti
            def chiave_seed(nome: str):
                p_camp = stats_camp.get(nome, {}).get("punti_totali", 0)
                p_glob = stats_glob.get(nome, {}).get("punti_totali", 0)
                return (-p_camp, -p_glob, random.random())

            ordinati = sorted(nomi_puliti, key=chiave_seed)
            partecipanti_seed = [
                {"nome": nome, "seed": idx + 1, "punti_rank": stats_camp.get(nome, {}).get("punti_totali", 0)}
                for idx, nome in enumerate(ordinati)
            ]

            bracket = _costruisci_bracket(partecipanti_seed, dim)
            oggi = date.today().isoformat()
            bracket_json = json.dumps(bracket, ensure_ascii=False)

            if _usa_postgres():
                cur.execute(
                    """
                    INSERT INTO tornei (
                        campionato_id, nome, categoria_atp, superficie, formato,
                        stato, data_creazione, bracket_json, punti_assegnati
                    )
                    VALUES (%s, %s, %s, %s, %s, 'in_corso', %s, %s, 0)
                    RETURNING *
                    """,
                    (
                        campionato_id,
                        payload.nome.strip(),
                        payload.categoria_atp,
                        payload.superficie,
                        payload.formato,
                        oggi,
                        bracket_json,
                    ),
                )
                riga = dict(cur.fetchone())
            else:
                cur.execute(
                    """
                    INSERT INTO tornei (
                        campionato_id, nome, categoria_atp, superficie, formato,
                        stato, data_creazione, bracket_json, punti_assegnati
                    )
                    VALUES (?, ?, ?, ?, ?, 'in_corso', ?, ?, 0)
                    """,
                    (
                        campionato_id,
                        payload.nome.strip(),
                        payload.categoria_atp,
                        payload.superficie,
                        payload.formato,
                        oggi,
                        bracket_json,
                    ),
                )
                nuovo_id = cur.lastrowid
                cur.execute("SELECT * FROM tornei WHERE id = ?", (nuovo_id,))
                riga = dict(cur.fetchone())
        conn.commit()

    riga["bracket"] = bracket
    return riga


@app.put("/api/tornei/{torneo_id}/match")
def aggiorna_match_torneo(torneo_id: int, agg: TorneoMatchUpdate):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("SELECT * FROM tornei WHERE id = %s"), (torneo_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Torneo non trovato.")
            torneo = dict(row)
            bracket: list[list[dict[str, Any]]] = json.loads(torneo["bracket_json"])

            if agg.turno_index >= len(bracket) or agg.match_index >= len(bracket[agg.turno_index]):
                raise HTTPException(status_code=400, detail="Match non valido.")

            match = bracket[agg.turno_index][agg.match_index]
            if agg.vincitore not in (match["giocatore_a"], match["giocatore_b"]):
                raise HTTPException(status_code=400, detail="Il vincitore deve essere uno dei due giocatori del match.")

            match["vincitore"] = agg.vincitore
            match["completato"] = True
            if agg.punteggio is not None:
                match["punteggio"] = agg.punteggio.strip()

            # Propaga al turno successivo
            if agg.turno_index + 1 < len(bracket):
                next_turno = bracket[agg.turno_index + 1]
                next_match = next_turno[agg.match_index // 2]
                if agg.match_index % 2 == 0:
                    next_match["giocatore_a"] = agg.vincitore
                else:
                    next_match["giocatore_b"] = agg.vincitore
                next_match["vincitore"] = None
                next_match["completato"] = False

            finale_completata = bracket[-1][0]["completato"] and bool(bracket[-1][0]["vincitore"])
            nuovo_stato = "completato" if finale_completata else "in_corso"
            punti_tot = 0

            if finale_completata:
                mappa_punti = _assegna_punti_torneo_a_partite(cur, torneo, bracket)
                punti_tot = sum(mappa_punti.values())

            bracket_json = json.dumps(bracket, ensure_ascii=False)
            cur.execute(
                _sql(
                    """
                    UPDATE tornei
                    SET bracket_json = %s, stato = %s, punti_assegnati = %s
                    WHERE id = %s
                    """
                ),
                (bracket_json, nuovo_stato, punti_tot, torneo_id),
            )
        conn.commit()

    torneo["bracket"] = bracket
    torneo["bracket_json"] = bracket_json
    torneo["stato"] = nuovo_stato
    torneo["punti_assegnati"] = punti_tot
    return torneo


@app.delete("/api/tornei/{torneo_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_torneo(torneo_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM tornei WHERE id = %s"), (torneo_id,))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Torneo non trovato.")
        conn.commit()
    return None