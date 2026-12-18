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

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = os.getenv("SQLITE_PATH", "sfide_tennis.db").strip()

CategoriaATP = Literal[
    "ATP 250",
    "ATP 500",
    "Masters 1000 — Indian Wells Open",
    "Masters 1000 — Miami Open",
    "Masters 1000 — Monte-Carlo Masters",
    "Masters 1000 — Madrid Open",
    "Masters 1000 — Internazionali d'Italia (Roma)",
    "Masters 1000 — Canadian Open",
    "Masters 1000 — Cincinnati Open",
    "Masters 1000 — Shanghai Masters",
    "Masters 1000 — Paris Masters",
    "Grand Slam — Australian Open",
    "Grand Slam — Roland Garros",
    "Grand Slam — Wimbledon",
    "Grand Slam — US Open",
]

SuperficieCampo = Literal["Cemento", "Erba", "Terra rossa"]

PUNTI_ATP_PER_CATEGORIA: dict[str, tuple[int, int]] = {
    "ATP 250": (250, 165),
    "ATP 500": (500, 330),
    "Masters 1000 — Indian Wells Open": (1000, 650),
    "Masters 1000 — Miami Open": (1000, 650),
    "Masters 1000 — Monte-Carlo Masters": (1000, 650),
    "Masters 1000 — Madrid Open": (1000, 650),
    "Masters 1000 — Internazionali d'Italia (Roma)": (1000, 650),
    "Masters 1000 — Canadian Open": (1000, 650),
    "Masters 1000 — Cincinnati Open": (1000, 650),
    "Masters 1000 — Shanghai Masters": (1000, 650),
    "Masters 1000 — Paris Masters": (1000, 650),
    "Grand Slam — Australian Open": (2000, 1300),
    "Grand Slam — Roland Garros": (2000, 1300),
    "Grand Slam — Wimbledon": (2000, 1300),
    "Grand Slam — US Open": (2000, 1300),
}

FORMATO_DIM = {"ottavi": 16, "quarti": 8, "semifinali": 4}


def _usa_postgres() -> bool:
    return bool(DATABASE_URL)


def _sql(query: str) -> str:
    return query if _usa_postgres() else query.replace("%s", "?")


class _SqliteRowCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, query: str, params: tuple = ()):
        self._cursor.execute(query, params)
        return self

    def fetchone(self):
        row = self._cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cursor.fetchall()]

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._cursor.close()


class _SqliteConnectionWrapper:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return _SqliteRowCursor(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._conn.commit()
        self._conn.close()


def get_connection():
    if _usa_postgres():
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    import sqlite3

    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return _SqliteConnectionWrapper(conn)


CREATE_CAMPIONATI_PG = """
CREATE TABLE IF NOT EXISTS campionati (
    id SERIAL PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    descrizione TEXT,
    data_creazione TEXT NOT NULL
);
"""

CREATE_CAMPIONATI_SQLITE = """
CREATE TABLE IF NOT EXISTS campionati (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE,
    descrizione TEXT,
    data_creazione TEXT NOT NULL
);
"""

CREATE_GIOCATORI_PG = """
CREATE TABLE IF NOT EXISTS giocatori (
    id SERIAL PRIMARY KEY,
    nome TEXT NOT NULL,
    cognome TEXT NOT NULL,
    note TEXT
);
"""

CREATE_GIOCATORI_SQLITE = """
CREATE TABLE IF NOT EXISTS giocatori (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    cognome TEXT NOT NULL,
    note TEXT
);
"""

CREATE_PARTITE_PG = """
CREATE TABLE IF NOT EXISTS partite (
    id SERIAL PRIMARY KEY,
    campionato_id INTEGER,
    data_partita TEXT NOT NULL,
    giocatore_a TEXT NOT NULL,
    giocatore_b TEXT NOT NULL,
    categoria_atp TEXT NOT NULL DEFAULT 'ATP 250',
    superficie TEXT NOT NULL DEFAULT 'Cemento',
    max_set INTEGER NOT NULL DEFAULT 3,
    set1_a INTEGER NOT NULL,
    set1_b INTEGER NOT NULL,
    set2_a INTEGER,
    set2_b INTEGER,
    set3_a INTEGER,
    set3_b INTEGER,
    vincitore TEXT NOT NULL,
    punti_a INTEGER NOT NULL,
    punti_b INTEGER NOT NULL
);
"""

CREATE_PARTITE_SQLITE = """
CREATE TABLE IF NOT EXISTS partite (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campionato_id INTEGER,
    data_partita TEXT NOT NULL,
    giocatore_a TEXT NOT NULL,
    giocatore_b TEXT NOT NULL,
    categoria_atp TEXT NOT NULL DEFAULT 'ATP 250',
    superficie TEXT NOT NULL DEFAULT 'Cemento',
    max_set INTEGER NOT NULL DEFAULT 3,
    set1_a INTEGER NOT NULL,
    set1_b INTEGER NOT NULL,
    set2_a INTEGER,
    set2_b INTEGER,
    set3_a INTEGER,
    set3_b INTEGER,
    vincitore TEXT NOT NULL,
    punti_a INTEGER NOT NULL,
    punti_b INTEGER NOT NULL
);
"""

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


def init_db():
    with get_connection() as conn:
        with conn.cursor() as cur:
            if _usa_postgres():
                cur.execute(CREATE_CAMPIONATI_PG)
                cur.execute(CREATE_GIOCATORI_PG)
                cur.execute(CREATE_PARTITE_PG)
                cur.execute(CREATE_TORNEI_PG)
            else:
                cur.execute(CREATE_CAMPIONATI_SQLITE)
                cur.execute(CREATE_GIOCATORI_SQLITE)
                cur.execute(CREATE_PARTITE_SQLITE)
                cur.execute(CREATE_TORNEI_SQLITE)

            cur.execute("SELECT COUNT(*) AS tot FROM campionati")
            if int(cur.fetchone()["tot"]) == 0:
                oggi = date.today().isoformat()
                cur.execute(
                    _sql(
                        "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (%s, %s, %s)"
                    ),
                    ("Campionato Generale", "Classifica principale", oggi),
                )
        conn.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Sfide Tennis API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CampionatoCreate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=100)
    descrizione: Optional[str] = Field(default=None, max_length=300)


class GiocatoreCreate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=60)
    cognome: str = Field(..., min_length=1, max_length=60)
    note: Optional[str] = Field(default=None, max_length=300)


class PartitaCreate(BaseModel):
    campionato_id: Optional[int] = None
    data_partita: str
    giocatore_a: str = Field(..., min_length=1)
    giocatore_b: str = Field(..., min_length=1)
    categoria_atp: CategoriaATP = "ATP 250"
    superficie: SuperficieCampo = "Cemento"
    max_set: Literal[1, 3] = 3
    set1_a: int = Field(..., ge=0, le=15)
    set1_b: int = Field(..., ge=0, le=15)
    set2_a: Optional[int] = Field(default=None, ge=0, le=15)
    set2_b: Optional[int] = Field(default=None, ge=0, le=15)
    set3_a: Optional[int] = Field(default=None, ge=0, le=15)
    set3_b: Optional[int] = Field(default=None, ge=0, le=15)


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


def _risolvi_campionato_id(cur, campionato_id: Optional[int]) -> int:
    if campionato_id is not None:
        cur.execute(_sql("SELECT id FROM campionati WHERE id = %s"), (campionato_id,))
        row = cur.fetchone()
        if row:
            return int(row["id"])
    cur.execute("SELECT id FROM campionati ORDER BY id ASC LIMIT 1")
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="Nessun campionato disponibile.")
    return int(row["id"])


def _calcola_vincitore_e_punti(p: PartitaCreate) -> tuple[str, int, int]:
    if p.giocatore_a.strip() == p.giocatore_b.strip():
        raise HTTPException(status_code=400, detail="I due giocatori devono essere diversi.")

    sets = [(p.set1_a, p.set1_b)]
    if p.max_set == 3:
        if p.set2_a is None or p.set2_b is None:
            raise HTTPException(status_code=400, detail="Inserisci il punteggio del 2° set.")
        sets.append((p.set2_a, p.set2_b))
        if p.set3_a is not None and p.set3_b is not None:
            sets.append((p.set3_a, p.set3_b))

    v_a = sum(1 for a, b in sets if a > b)
    v_b = sum(1 for a, b in sets if b > a)
    if v_a == v_b:
        raise HTTPException(status_code=400, detail="La partita non può terminare in parità.")

    vincitore = p.giocatore_a.strip() if v_a > v_b else p.giocatore_b.strip()
    p_vinc, p_perd = PUNTI_ATP_PER_CATEGORIA.get(p.categoria_atp, (250, 165))
    punti_a = p_vinc if vincitore == p.giocatore_a.strip() else p_perd
    punti_b = p_vinc if vincitore == p.giocatore_b.strip() else p_perd
    return vincitore, punti_a, punti_b


def calcola_statistiche_partite(righe: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}

    def ensure(nome: str):
        if nome not in stats:
            stats[nome] = {
                "giocatore": nome,
                "partite_giocate": 0,
                "partite_vinte": 0,
                "percentuale_vittorie": 0.0,
                "set_vinti": 0,
                "set_persi": 0,
                "game_vinti": 0,
                "game_persi": 0,
                "punti_totali": 0,
            }

    for r in righe:
        ga, gb = r["giocatore_a"], r["giocatore_b"]
        ensure(ga)
        ensure(gb)
        stats[ga]["partite_giocate"] += 1
        stats[gb]["partite_giocate"] += 1
        if r["vincitore"] == ga:
            stats[ga]["partite_vinte"] += 1
        elif r["vincitore"] == gb:
            stats[gb]["partite_vinte"] += 1
        stats[ga]["punti_totali"] += int(r["punti_a"] or 0)
        stats[gb]["punti_totali"] += int(r["punti_b"] or 0)

        coppie = [(r["set1_a"], r["set1_b"]), (r["set2_a"], r["set2_b"]), (r["set3_a"], r["set3_b"])]
        for a, b in coppie:
            if a is None or b is None:
                continue
            stats[ga]["game_vinti"] += int(a)
            stats[ga]["game_persi"] += int(b)
            stats[gb]["game_vinti"] += int(b)
            stats[gb]["game_persi"] += int(a)
            if a > b:
                stats[ga]["set_vinti"] += 1
                stats[gb]["set_persi"] += 1
            elif b > a:
                stats[gb]["set_vinti"] += 1
                stats[ga]["set_persi"] += 1

    for s in stats.values():
        g = s["partite_giocate"]
        s["percentuale_vittorie"] = round((s["partite_vinte"] / g) * 100, 1) if g else 0.0
    return stats


# --- CAMPIONATI ---
@app.get("/api/campionati")
def lista_campionati():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.*, COUNT(p.id) AS numero_partite
                FROM campionati c
                LEFT JOIN partite p ON p.campionato_id = c.id
                GROUP BY c.id
                ORDER BY c.id ASC
                """
            )
            return cur.fetchall()


@app.post("/api/campionati", status_code=status.HTTP_201_CREATED)
def crea_campionato(payload: CampionatoCreate):
    oggi = date.today().isoformat()
    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                if _usa_postgres():
                    cur.execute(
                        "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (%s, %s, %s) RETURNING *",
                        (payload.nome.strip(), payload.descrizione, oggi),
                    )
                    return dict(cur.fetchone())
                cur.execute(
                    "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (?, ?, ?)",
                    (payload.nome.strip(), payload.descrizione, oggi),
                )
                nuovo_id = cur.lastrowid
                cur.execute("SELECT * FROM campionati WHERE id = ?", (nuovo_id,))
                return dict(cur.fetchone())
            except Exception:
                raise HTTPException(status_code=400, detail="Esiste già un campionato con questo nome.")


@app.put("/api/campionati/{campionato_id}")
def aggiorna_campionato(campionato_id: int, payload: CampionatoCreate):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("UPDATE campionati SET nome = %s, descrizione = %s WHERE id = %s"),
                (payload.nome.strip(), payload.descrizione, campionato_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Campionato non trovato.")
            cur.execute(_sql("SELECT * FROM campionati WHERE id = %s"), (campionato_id,))
            return dict(cur.fetchone())


@app.delete("/api/campionati/{campionato_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_campionato(campionato_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM partite WHERE campionato_id = %s"), (campionato_id,))
            cur.execute(_sql("DELETE FROM tornei WHERE campionato_id = %s"), (campionato_id,))
            cur.execute(_sql("DELETE FROM campionati WHERE id = %s"), (campionato_id,))
            if cur.rowcount == 0:
                conn.commit()
                raise HTTPException(status_code=404, detail="Campionato non trovato.")
            cur.execute("SELECT COUNT(*) AS tot FROM campionati")
            if int(cur.fetchone()["tot"]) == 0:
                oggi = date.today().isoformat()
                cur.execute(
                    _sql("INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (%s, %s, %s)"),
                    ("Campionato Generale", "Classifica principale", oggi),
                )
        conn.commit()
    return None


# --- GIOCATORI ---
@app.get("/api/giocatori")
def lista_giocatori():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM giocatori ORDER BY cognome ASC, nome ASC")
            rows = cur.fetchall()
            for r in rows:
                r["nome_completo"] = f"{r['nome']} {r['cognome']}".strip()
            return rows


@app.post("/api/giocatori", status_code=status.HTTP_201_CREATED)
def crea_giocatore(payload: GiocatoreCreate):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if _usa_postgres():
                cur.execute(
                    "INSERT INTO giocatori (nome, cognome, note) VALUES (%s, %s, %s) RETURNING *",
                    (payload.nome.strip(), payload.cognome.strip(), payload.note),
                )
                row = dict(cur.fetchone())
            else:
                cur.execute(
                    "INSERT INTO giocatori (nome, cognome, note) VALUES (?, ?, ?)",
                    (payload.nome.strip(), payload.cognome.strip(), payload.note),
                )
                cur.execute("SELECT * FROM giocatori WHERE id = ?", (cur.lastrowid,))
                row = dict(cur.fetchone())
            row["nome_completo"] = f"{row['nome']} {row['cognome']}".strip()
            return row


@app.put("/api/giocatori/{giocatore_id}")
def aggiorna_giocatore(giocatore_id: int, payload: GiocatoreCreate):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("UPDATE giocatori SET nome = %s, cognome = %s, note = %s WHERE id = %s"),
                (payload.nome.strip(), payload.cognome.strip(), payload.note, giocatore_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Giocatore non trovato.")
            cur.execute(_sql("SELECT * FROM giocatori WHERE id = %s"), (giocatore_id,))
            row = dict(cur.fetchone())
            row["nome_completo"] = f"{row['nome']} {row['cognome']}".strip()
            return row


@app.delete("/api/giocatori/{giocatore_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_giocatore(giocatore_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM giocatori WHERE id = %s"), (giocatore_id,))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Giocatore non trovato.")
        conn.commit()
    return None


# --- PARTITE & STATISTICHE ---
@app.get("/api/partite")
def lista_partite(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(
                    _sql("SELECT * FROM partite WHERE campionato_id = %s ORDER BY data_partita DESC, id DESC"),
                    (campionato_id,),
                )
            else:
                cur.execute("SELECT * FROM partite ORDER BY data_partita DESC, id DESC")
            return cur.fetchall()


@app.post("/api/partite", status_code=status.HTTP_201_CREATED)
def crea_partita(payload: PartitaCreate):
    vincitore, punti_a, punti_b = _calcola_vincitore_e_punti(payload)
    with get_connection() as conn:
        with conn.cursor() as cur:
            camp_id = _risolvi_campionato_id(cur, payload.campionato_id)
            params = (
                camp_id,
                payload.data_partita,
                payload.giocatore_a.strip(),
                payload.giocatore_b.strip(),
                payload.categoria_atp,
                payload.superficie,
                payload.max_set,
                payload.set1_a,
                payload.set1_b,
                payload.set2_a,
                payload.set2_b,
                payload.set3_a,
                payload.set3_b,
                vincitore,
                punti_a,
                punti_b,
            )
            if _usa_postgres():
                cur.execute(
                    """
                    INSERT INTO partite (
                        campionato_id, data_partita, giocatore_a, giocatore_b,
                        categoria_atp, superficie, max_set,
                        set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                        vincitore, punti_a, punti_b
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
                    """,
                    params,
                )
                return dict(cur.fetchone())
            cur.execute(
                """
                INSERT INTO partite (
                    campionato_id, data_partita, giocatore_a, giocatore_b,
                    categoria_atp, superficie, max_set,
                    set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                    vincitore, punti_a, punti_b
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                params,
            )
            cur.execute("SELECT * FROM partite WHERE id = ?", (cur.lastrowid,))
            return dict(cur.fetchone())


@app.put("/api/partite/{partita_id}")
def aggiorna_partita(partita_id: int, payload: PartitaCreate):
    vincitore, punti_a, punti_b = _calcola_vincitore_e_punti(payload)
    with get_connection() as conn:
        with conn.cursor() as cur:
            camp_id = _risolvi_campionato_id(cur, payload.campionato_id)
            cur.execute(
                _sql(
                    """
                    UPDATE partite SET
                        campionato_id = %s, data_partita = %s, giocatore_a = %s, giocatore_b = %s,
                        categoria_atp = %s, superficie = %s, max_set = %s,
                        set1_a = %s, set1_b = %s, set2_a = %s, set2_b = %s, set3_a = %s, set3_b = %s,
                        vincitore = %s, punti_a = %s, punti_b = %s
                    WHERE id = %s
                    """
                ),
                (
                    camp_id,
                    payload.data_partita,
                    payload.giocatore_a.strip(),
                    payload.giocatore_b.strip(),
                    payload.categoria_atp,
                    payload.superficie,
                    payload.max_set,
                    payload.set1_a,
                    payload.set1_b,
                    payload.set2_a,
                    payload.set2_b,
                    payload.set3_a,
                    payload.set3_b,
                    vincitore,
                    punti_a,
                    punti_b,
                    partita_id,
                ),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Partita non trovata.")
            cur.execute(_sql("SELECT * FROM partite WHERE id = %s"), (partita_id,))
            return dict(cur.fetchone())


@app.delete("/api/partite/{partita_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_partita(partita_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM partite WHERE id = %s"), (partita_id,))
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Partita non trovata.")
        conn.commit()
    return None


@app.get("/api/statistiche")
def statistiche(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(_sql("SELECT * FROM partite WHERE campionato_id = %s"), (campionato_id,))
            else:
                cur.execute("SELECT * FROM partite")
            righe = cur.fetchall()
    return calcola_statistiche_partite(righe)


# --- TORNEI ---
def _calcola_punti_torneo_mappa(categoria_atp: str) -> dict[str, int]:
    punti_base, _ = PUNTI_ATP_PER_CATEGORIA.get(categoria_atp, (2000, 1300))
    return {
        "vincitore": punti_base,
        "finalista": round(punti_base * 0.6),
        "semifinale": round(punti_base * 0.36),
        "quarti": round(punti_base * 0.18),
        "ottavi": round(punti_base * 0.09),
    }


def _costruisci_bracket(giocatori_ordinati: list[dict[str, Any]], dim: int) -> list[list[dict[str, Any]]]:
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

    ordine_slot = [i for i in range(1, dim - 1)]
    random.shuffle(ordine_slot)
    idx_resto = 0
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
        r1.append(
            {
                "id": f"r0-m{m}",
                "giocatore_a": nome_a,
                "giocatore_b": nome_b,
                "seed_a": ga["seed"] if ga else None,
                "seed_b": gb["seed"] if gb else None,
                "punteggio": "BYE" if completato else "",
                "vincitore": vincitore,
                "completato": completato,
            }
        )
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
            turno.append(
                {
                    "id": f"r{turno_idx}-m{m}",
                    "giocatore_a": ga,
                    "giocatore_b": gb,
                    "seed_a": None,
                    "seed_b": None,
                    "punteggio": "",
                    "vincitore": None,
                    "completato": False,
                }
            )
        turni.append(turno)
        cur_matches //= 2
        turno_idx += 1
    return turni


def _assegna_punti_torneo_a_partite(cur, torneo_row: dict, turni: list[list[dict[str, Any]]]) -> dict[str, int]:
    campionato_id = torneo_row["campionato_id"]
    data_torneo = torneo_row["data_creazione"]
    categoria = torneo_row["categoria_atp"]
    superficie = torneo_row["superficie"]
    scala_punti = _calcola_punti_torneo_mappa(categoria)
    cat_torneo = f"Torneo #{torneo_row['id']} — {torneo_row['nome']}"

    ultimo_turno: dict[str, int] = {}
    for t_idx, turno in enumerate(turni):
        for m in turno:
            for g in (m["giocatore_a"], m["giocatore_b"]):
                if g:
                    ultimo_turno[g] = max(ultimo_turno.get(g, -1), t_idx)

    m_finale = turni[-1][0]
    campione = m_finale["vincitore"]
    finalista = m_finale["giocatore_b"] if m_finale["giocatore_a"] == campione else m_finale["giocatore_a"]

    cur.execute(
        _sql("DELETE FROM partite WHERE campionato_id = %s AND categoria_atp = %s"),
        (campionato_id, cat_torneo),
    )

    total_turni = len(turni)
    punti_giocatore: dict[str, int] = {}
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

    for t_idx, turno in enumerate(turni):
        is_finale = t_idx == total_turni - 1
        for m in turno:
            if not m["completato"] or not m["vincitore"]:
                continue
            ga, gb = m["giocatore_a"], m["giocatore_b"]
            if not ga or not gb:
                continue
            pa = punti_giocatore.get(ga, 0) if is_finale else 0
            pb = punti_giocatore.get(gb, 0) if is_finale else 0
            cur.execute(
                _sql(
                    """
                    INSERT INTO partite (
                        campionato_id, data_partita, giocatore_a, giocatore_b,
                        categoria_atp, superficie, max_set,
                        set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                        vincitore, punti_a, punti_b
                    ) VALUES (%s,%s,%s,%s,%s,%s,1,1,0,NULL,NULL,NULL,NULL,%s,%s,%s)
                    """
                ),
                (campionato_id, data_torneo, ga, gb, cat_torneo, superficie, m["vincitore"], pa, pb),
            )
    return punti_giocatore


@app.get("/api/tornei")
def lista_tornei(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(_sql("SELECT * FROM tornei WHERE campionato_id = %s ORDER BY id DESC"), (campionato_id,))
            else:
                cur.execute("SELECT * FROM tornei ORDER BY id DESC")
            righe = cur.fetchall()
    for r in righe:
        r["bracket"] = json.loads(r["bracket_json"])
    return righe


@app.post("/api/tornei", status_code=status.HTTP_201_CREATED)
def crea_torneo(payload: TorneoCreate):
    dim = FORMATO_DIM[payload.formato]
    nomi_puliti: list[str] = []
    visti = set()
    for n in payload.giocatori:
        s = (n or "").strip()
        if s and s.lower() not in visti:
            visti.add(s.lower())
            nomi_puliti.append(s)

    if len(nomi_puliti) < 2:
        raise HTTPException(status_code=400, detail="Seleziona almeno 2 giocatori.")
    if len(nomi_puliti) > dim:
        raise HTTPException(status_code=400, detail=f"Massimo {dim} giocatori per il formato {payload.formato}.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            camp_id = _risolvi_campionato_id(cur, payload.campionato_id)
            cur.execute(_sql("SELECT * FROM partite WHERE campionato_id = %s"), (camp_id,))
            stats_camp = calcola_statistiche_partite(cur.fetchall())
            cur.execute("SELECT * FROM partite")
            stats_glob = calcola_statistiche_partite(cur.fetchall())

            ordinati = sorted(
                nomi_puliti,
                key=lambda nome: (
                    -stats_camp.get(nome, {}).get("punti_totali", 0),
                    -stats_glob.get(nome, {}).get("punti_totali", 0),
                    random.random(),
                ),
            )
            partecipanti_seed = [
                {"nome": nome, "seed": idx + 1} for idx, nome in enumerate(ordinati)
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
                    ) VALUES (%s,%s,%s,%s,%s,'in_corso',%s,%s,0) RETURNING *
                    """,
                    (camp_id, payload.nome.strip(), payload.categoria_atp, payload.superficie, payload.formato, oggi, bracket_json),
                )
                riga = dict(cur.fetchone())
            else:
                cur.execute(
                    """
                    INSERT INTO tornei (
                        campionato_id, nome, categoria_atp, superficie, formato,
                        stato, data_creazione, bracket_json, punti_assegnati
                    ) VALUES (?,?,?,?,?,'in_corso',?,?,0)
                    """,
                    (camp_id, payload.nome.strip(), payload.categoria_atp, payload.superficie, payload.formato, oggi, bracket_json),
                )
                cur.execute("SELECT * FROM tornei WHERE id = ?", (cur.lastrowid,))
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
                raise HTTPException(status_code=400, detail="Vincitore non valido per questo match.")

            vecchio_vincitore = match.get("vincitore")
            match["vincitore"] = agg.vincitore
            match["completato"] = True
            if agg.punteggio is not None:
                match["punteggio"] = agg.punteggio.strip()

            if agg.turno_index + 1 < len(bracket):
                next_match = bracket[agg.turno_index + 1][agg.match_index // 2]
                if agg.match_index % 2 == 0:
                    next_match["giocatore_a"] = agg.vincitore
                else:
                    next_match["giocatore_b"] = agg.vincitore

                if vecchio_vincitore and vecchio_vincitore != agg.vincitore:
                    next_match["vincitore"] = None
                    next_match["completato"] = False
                    next_match["punteggio"] = ""
                    for t_idx in range(agg.turno_index + 2, len(bracket)):
                        for m in bracket[t_idx]:
                            if m["giocatore_a"] == vecchio_vincitore:
                                m["giocatore_a"] = None
                            if m["giocatore_b"] == vecchio_vincitore:
                                m["giocatore_b"] = None
                            if m["vincitore"] == vecchio_vincitore:
                                m["vincitore"] = None
                                m["completato"] = False
                                m["punteggio"] = ""
                else:
                    next_match["vincitore"] = None
                    next_match["completato"] = False

            finale_completata = bool(bracket[-1][0]["completato"] and bracket[-1][0]["vincitore"])
            nuovo_stato = "completato" if finale_completata else "in_corso"
            punti_tot = 0
            cat_torneo = f"Torneo #{torneo_id} — {torneo['nome']}"
            if finale_completata:
                mappa = _assegna_punti_torneo_a_partite(cur, torneo, bracket)
                punti_tot = sum(mappa.values())
            else:
                cur.execute(
                    _sql("DELETE FROM partite WHERE campionato_id = %s AND categoria_atp = %s"),
                    (torneo["campionato_id"], cat_torneo),
                )

            bracket_json = json.dumps(bracket, ensure_ascii=False)
            cur.execute(
                _sql("UPDATE tornei SET bracket_json = %s, stato = %s, punti_assegnati = %s WHERE id = %s"),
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
            cur.execute(_sql("SELECT campionato_id, nome FROM tornei WHERE id = %s"), (torneo_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Torneo non trovato.")
            cat_torneo = f"Torneo #{torneo_id} — {row['nome']}"
            cur.execute(
                _sql("DELETE FROM partite WHERE campionato_id = %s AND categoria_atp = %s"),
                (row["campionato_id"], cat_torneo),
            )
            cur.execute(_sql("DELETE FROM tornei WHERE id = %s"), (torneo_id,))
        conn.commit()
    return None
