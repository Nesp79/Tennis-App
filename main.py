import os
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal, Optional

import psycopg
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel, Field


DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = "tennis.db"

CategoriaATP = Literal[
    "ATP 250",
    "ATP 500",
    "ATP 1000",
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
    "ATP 1000": (1000, 650),
    "Masters 1000 — Indian Wells Open": (1000, 650),
    "Masters 1000 — Miami Open": (1000, 650),
    "Masters 1000 — Monte-Carlo Masters": (1000, 650),
    "Masters 1000 — Madrid Open": (1000, 650),
    "Masters 1000 — Internazionali d'Italia (Roma)": (1000, 650),
    "Masters 1000 — Canadian Open": (1000, 650),
    "Masters 1000 — Cincinnati Open": (1000, 650),
    "Masters 1000 — Shanghai Masters": (1000, 650),
    "Masters 1000 — Paris Masters": (1000, 650),
    "Grand Slam — Australian Open": (2000, 1200),
    "Grand Slam — Roland Garros": (2000, 1200),
    "Grand Slam — Wimbledon": (2000, 1200),
    "Grand Slam — US Open": (2000, 1200),
}

CREATE_CAMPIONATI_PG = """
CREATE TABLE IF NOT EXISTS campionati (
    id SERIAL PRIMARY KEY,
    nome TEXT NOT NULL,
    descrizione TEXT,
    data_creazione TEXT NOT NULL
);
"""

CREATE_CAMPIONATI_SQLITE = """
CREATE TABLE IF NOT EXISTS campionati (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    descrizione TEXT,
    data_creazione TEXT NOT NULL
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
    set1_a INTEGER,
    set1_b INTEGER,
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
    set1_a INTEGER,
    set1_b INTEGER,
    set2_a INTEGER,
    set2_b INTEGER,
    set3_a INTEGER,
    set3_b INTEGER,
    vincitore TEXT NOT NULL,
    punti_a INTEGER NOT NULL,
    punti_b INTEGER NOT NULL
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


def _usa_postgres() -> bool:
    return bool(DATABASE_URL)


def _norm_url_pg(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def _sql(query_pg: str) -> str:
    """Converte i segnaposto %s in ? quando si usa SQLite in locale."""
    if _usa_postgres():
        return query_pg
    return query_pg.replace("%s", "?")


def get_connection():
    if _usa_postgres():
        return psycopg.connect(_norm_url_pg(DATABASE_URL), row_factory=dict_row)
    import sqlite3

    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        with conn.cursor() as cur:
            if _usa_postgres():
                cur.execute(CREATE_CAMPIONATI_PG)
                cur.execute(CREATE_PARTITE_PG)
                cur.execute(CREATE_GIOCATORI_PG)
                cur.execute(
                    "ALTER TABLE partite ADD COLUMN IF NOT EXISTS campionato_id INTEGER"
                )
                cur.execute(
                    "ALTER TABLE partite ADD COLUMN IF NOT EXISTS categoria_atp TEXT NOT NULL DEFAULT 'ATP 250'"
                )
                cur.execute(
                    "ALTER TABLE partite ADD COLUMN IF NOT EXISTS superficie TEXT NOT NULL DEFAULT 'Cemento'"
                )
                cur.execute(
                    "ALTER TABLE partite ADD COLUMN IF NOT EXISTS max_set INTEGER NOT NULL DEFAULT 3"
                )
                for col in ("set1_a", "set1_b", "set2_a", "set2_b", "set3_a", "set3_b"):
                    cur.execute(f"ALTER TABLE partite ALTER COLUMN {col} DROP NOT NULL")
            else:
                cur.execute(CREATE_CAMPIONATI_SQLITE)
                cur.execute(CREATE_PARTITE_SQLITE)
                cur.execute(CREATE_GIOCATORI_SQLITE)
                cur.execute("PRAGMA table_info(partite)")
                colonne = [r["name"] for r in cur.fetchall()]
                if "campionato_id" not in colonne:
                    cur.execute("ALTER TABLE partite ADD COLUMN campionato_id INTEGER")
                if "categoria_atp" not in colonne:
                    cur.execute(
                        "ALTER TABLE partite ADD COLUMN categoria_atp TEXT NOT NULL DEFAULT 'ATP 250'"
                    )
                if "superficie" not in colonne:
                    cur.execute(
                        "ALTER TABLE partite ADD COLUMN superficie TEXT NOT NULL DEFAULT 'Cemento'"
                    )
                if "max_set" not in colonne:
                    cur.execute(
                        "ALTER TABLE partite ADD COLUMN max_set INTEGER NOT NULL DEFAULT 3"
                    )

            # Crea un campionato predefinito se la tabella è vuota
            cur.execute("SELECT id FROM campionati ORDER BY id ASC LIMIT 1")
            primo_campionato = cur.fetchone()
            if not primo_campionato:
                oggi = date.today().isoformat()
                if _usa_postgres():
                    cur.execute(
                        """
                        INSERT INTO campionati (nome, descrizione, data_creazione)
                        VALUES (%s, %s, %s)
                        RETURNING id
                        """,
                        ("Campionato Generale", "Classifica principale", oggi),
                    )
                    default_id = cur.fetchone()["id"]
                else:
                    cur.execute(
                        "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (?, ?, ?)",
                        ("Campionato Generale", "Classifica principale", oggi),
                    )
                    default_id = cur.lastrowid
            else:
                default_id = primo_campionato["id"]

            # Associa eventuali partite storiche senza campionato al primo campionato disponibile
            cur.execute(
                _sql("UPDATE partite SET campionato_id = %s WHERE campionato_id IS NULL"),
                (default_id,),
            )
        conn.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Registro Partite Tennis", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------------
# CAMPIONATI
# -------------------------
class CampionatoCreate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=100)
    descrizione: Optional[str] = Field(default=None, max_length=300)


class CampionatoOut(BaseModel):
    id: int
    nome: str
    descrizione: Optional[str] = None
    data_creazione: str
    numero_partite: int = 0


def _formatta_campionato(row: dict) -> dict:
    return {
        "id": row["id"],
        "nome": (row["nome"] or "").strip(),
        "descrizione": (row["descrizione"] or "").strip() or None,
        "data_creazione": row["data_creazione"],
        "numero_partite": int(row.get("numero_partite") or 0),
    }


@app.get("/api/campionati", response_model=list[CampionatoOut])
def lista_campionati():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.id, c.nome, c.descrizione, c.data_creazione,
                       COUNT(p.id) AS numero_partite
                FROM campionati c
                LEFT JOIN partite p ON p.campionato_id = c.id
                GROUP BY c.id, c.nome, c.descrizione, c.data_creazione
                ORDER BY c.id ASC
                """
            )
            righe = cur.fetchall()
    return [_formatta_campionato(dict(r)) for r in righe]


@app.post("/api/campionati", response_model=CampionatoOut, status_code=status.HTTP_201_CREATED)
def crea_campionato(campionato: CampionatoCreate):
    nome = campionato.nome.strip()
    descrizione = (
        campionato.descrizione.strip()
        if campionato.descrizione and campionato.descrizione.strip()
        else None
    )
    if not nome:
        raise HTTPException(status_code=400, detail="Il nome del campionato è obbligatorio.")

    oggi = date.today().isoformat()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("SELECT id FROM campionati WHERE LOWER(TRIM(nome)) = LOWER(%s)"),
                (nome,),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=400,
                    detail="Esiste già un campionato con questo nome.",
                )

            if _usa_postgres():
                cur.execute(
                    """
                    INSERT INTO campionati (nome, descrizione, data_creazione)
                    VALUES (%s, %s, %s)
                    RETURNING id, nome, descrizione, data_creazione
                    """,
                    (nome, descrizione, oggi),
                )
                riga = dict(cur.fetchone())
            else:
                cur.execute(
                    "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (?, ?, ?)",
                    (nome, descrizione, oggi),
                )
                nuovo_id = cur.lastrowid
                cur.execute(
                    "SELECT id, nome, descrizione, data_creazione FROM campionati WHERE id = ?",
                    (nuovo_id,),
                )
                riga = dict(cur.fetchone())
        conn.commit()

    riga["numero_partite"] = 0
    return _formatta_campionato(riga)


@app.put("/api/campionati/{campionato_id}", response_model=CampionatoOut)
def aggiorna_campionato(campionato_id: int, campionato: CampionatoCreate):
    nome = campionato.nome.strip()
    descrizione = (
        campionato.descrizione.strip()
        if campionato.descrizione and campionato.descrizione.strip()
        else None
    )
    if not nome:
        raise HTTPException(status_code=400, detail="Il nome del campionato è obbligatorio.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("SELECT id FROM campionati WHERE id = %s"),
                (campionato_id,),
            )
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Campionato non trovato.")

            cur.execute(
                _sql(
                    "SELECT id FROM campionati WHERE id <> %s AND LOWER(TRIM(nome)) = LOWER(%s)"
                ),
                (campionato_id, nome),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=400,
                    detail="Esiste già un altro campionato con questo nome.",
                )

            cur.execute(
                _sql(
                    """
                    UPDATE campionati
                    SET nome = %s, descrizione = %s
                    WHERE id = %s
                    """
                ),
                (nome, descrizione, campionato_id),
            )
            cur.execute(
                _sql(
                    """
                    SELECT c.id, c.nome, c.descrizione, c.data_creazione,
                           COUNT(p.id) AS numero_partite
                    FROM campionati c
                    LEFT JOIN partite p ON p.campionato_id = c.id
                    WHERE c.id = %s
                    GROUP BY c.id, c.nome, c.descrizione, c.data_creazione
                    """
                ),
                (campionato_id,),
            )
            riga = dict(cur.fetchone())
        conn.commit()

    return _formatta_campionato(riga)


@app.delete("/api/campionati/{campionato_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_campionato(campionato_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("DELETE FROM partite WHERE campionato_id = %s"),
                (campionato_id,),
            )
            cur.execute(
                _sql("DELETE FROM campionati WHERE id = %s"),
                (campionato_id,),
            )
            eliminati = cur.rowcount
            if eliminati == 0:
                conn.commit()
                raise HTTPException(status_code=404, detail="Campionato non trovato.")

            # Se era l'ultimo campionato rimasto, ne crea uno predefinito pulito
            cur.execute("SELECT COUNT(*) AS tot FROM campionati")
            rimasti = int(cur.fetchone()["tot"])
            if rimasti == 0:
                oggi = date.today().isoformat()
                cur.execute(
                    _sql(
                        "INSERT INTO campionati (nome, descrizione, data_creazione) VALUES (%s, %s, %s)"
                    ),
                    ("Campionato Generale", "Classifica principale", oggi),
                )
        conn.commit()

    return None


# -------------------------
# GIOCATORI
# -------------------------
class GiocatoreCreate(BaseModel):
    nome: str = Field(..., min_length=1, max_length=60)
    cognome: str = Field(..., min_length=1, max_length=60)
    note: Optional[str] = Field(default=None, max_length=300)


class GiocatoreOut(BaseModel):
    id: int
    nome: str
    cognome: str
    note: Optional[str] = None
    nome_completo: str


def _formatta_giocatore(row: dict) -> dict:
    nome = (row["nome"] or "").strip()
    cognome = (row["cognome"] or "").strip()
    note_pulite = (row["note"] or "").strip() or None
    return {
        "id": row["id"],
        "nome": nome,
        "cognome": cognome,
        "note": note_pulite,
        "nome_completo": f"{nome} {cognome}".strip(),
    }


@app.get("/api/giocatori", response_model=list[GiocatoreOut])
def lista_giocatori():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, nome, cognome, note
                FROM giocatori
                ORDER BY LOWER(cognome) ASC, LOWER(nome) ASC, id ASC
                """
            )
            righe = cur.fetchall()
    return [_formatta_giocatore(dict(r)) for r in righe]


@app.post("/api/giocatori", response_model=GiocatoreOut, status_code=status.HTTP_201_CREATED)
def crea_giocatore(giocatore: GiocatoreCreate):
    nome = giocatore.nome.strip()
    cognome = giocatore.cognome.strip()
    note = giocatore.note.strip() if giocatore.note and giocatore.note.strip() else None

    if not nome or not cognome:
        raise HTTPException(status_code=400, detail="Nome e cognome sono obbligatori.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql(
                    """
                    SELECT id FROM giocatori
                    WHERE LOWER(TRIM(nome)) = LOWER(%s)
                      AND LOWER(TRIM(cognome)) = LOWER(%s)
                    """
                ),
                (nome, cognome),
            )
            esistente = cur.fetchone()
            if esistente:
                raise HTTPException(
                    status_code=400,
                    detail="Questo giocatore è già presente nell'anagrafica.",
                )

            if _usa_postgres():
                cur.execute(
                    """
                    INSERT INTO giocatori (nome, cognome, note)
                    VALUES (%s, %s, %s)
                    RETURNING id, nome, cognome, note
                    """,
                    (nome, cognome, note),
                )
                riga = cur.fetchone()
            else:
                cur.execute(
                    _sql("INSERT INTO giocatori (nome, cognome, note) VALUES (%s, %s, %s)"),
                    (nome, cognome, note),
                )
                nuovo_id = cur.lastrowid
                cur.execute(
                    "SELECT id, nome, cognome, note FROM giocatori WHERE id = ?",
                    (nuovo_id,),
                )
                riga = cur.fetchone()
        conn.commit()

    return _formatta_giocatore(dict(riga))


@app.put("/api/giocatori/{giocatore_id}", response_model=GiocatoreOut)
def aggiorna_giocatore(giocatore_id: int, giocatore: GiocatoreCreate):
    nome = giocatore.nome.strip()
    cognome = giocatore.cognome.strip()
    note = giocatore.note.strip() if giocatore.note and giocatore.note.strip() else None

    if not nome or not cognome:
        raise HTTPException(status_code=400, detail="Nome e cognome sono obbligatori.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                _sql("SELECT id, nome, cognome, note FROM giocatori WHERE id = %s"),
                (giocatore_id,),
            )
            attuale = cur.fetchone()
            if not attuale:
                raise HTTPException(status_code=404, detail="Giocatore non trovato.")

            vecchio_nome_completo = f"{(attuale['nome'] or '').strip()} {(attuale['cognome'] or '').strip()}".strip()
            nuovo_nome_completo = f"{nome} {cognome}".strip()

            cur.execute(
                _sql(
                    """
                    SELECT id FROM giocatori
                    WHERE id <> %s
                      AND LOWER(TRIM(nome)) = LOWER(%s)
                      AND LOWER(TRIM(cognome)) = LOWER(%s)
                    """
                ),
                (giocatore_id, nome, cognome),
            )
            duplicato = cur.fetchone()
            if duplicato:
                raise HTTPException(
                    status_code=400,
                    detail="Esiste già un altro giocatore con questo nome e cognome.",
                )

            cur.execute(
                _sql(
                    """
                    UPDATE giocatori
                    SET nome = %s, cognome = %s, note = %s
                    WHERE id = %s
                    """
                ),
                (nome, cognome, note, giocatore_id),
            )

            if vecchio_nome_completo and vecchio_nome_completo != nuovo_nome_completo:
                cur.execute(
                    _sql("UPDATE partite SET giocatore_a = %s WHERE giocatore_a = %s"),
                    (nuovo_nome_completo, vecchio_nome_completo),
                )
                cur.execute(
                    _sql("UPDATE partite SET giocatore_b = %s WHERE giocatore_b = %s"),
                    (nuovo_nome_completo, vecchio_nome_completo),
                )
                cur.execute(
                    _sql("UPDATE partite SET vincitore = %s WHERE vincitore = %s"),
                    (nuovo_nome_completo, vecchio_nome_completo),
                )

            cur.execute(
                _sql("SELECT id, nome, cognome, note FROM giocatori WHERE id = %s"),
                (giocatore_id,),
            )
            riga = cur.fetchone()
        conn.commit()

    return _formatta_giocatore(dict(riga))


@app.delete("/api/giocatori/{giocatore_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_giocatore(giocatore_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM giocatori WHERE id = %s"), (giocatore_id,))
            eliminati = cur.rowcount
        conn.commit()

    if eliminati == 0:
        raise HTTPException(status_code=404, detail="Giocatore non trovato")
    return None


# -------------------------
# PARTITE & STATISTICHE
# -------------------------
class PartitaCreate(BaseModel):
    campionato_id: Optional[int] = None
    data_partita: str = Field(..., min_length=10, max_length=10)  # YYYY-MM-DD
    giocatore_a: str = Field(..., min_length=1, max_length=120)
    giocatore_b: str = Field(..., min_length=1, max_length=120)
    categoria_atp: CategoriaATP = "ATP 250"
    superficie: SuperficieCampo = "Cemento"
    max_set: Literal[1, 3] = 3
    set1_a: Optional[int] = Field(default=None, ge=0, le=15)
    set1_b: Optional[int] = Field(default=None, ge=0, le=15)
    set2_a: Optional[int] = Field(default=None, ge=0, le=7)
    set2_b: Optional[int] = Field(default=None, ge=0, le=7)
    set3_a: Optional[int] = Field(default=None, ge=0, le=15)
    set3_b: Optional[int] = Field(default=None, ge=0, le=15)


class PartitaOut(PartitaCreate):
    id: int
    vincitore: str
    punti_a: int
    punti_b: int


def _risolvi_campionato_id(cur, campionato_id: Optional[int]) -> int:
    if campionato_id is not None:
        cur.execute(_sql("SELECT id FROM campionati WHERE id = %s"), (campionato_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="Campionato selezionato non valido.")
        return int(row["id"])

    cur.execute("SELECT id FROM campionati ORDER BY id ASC LIMIT 1")
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="Nessun campionato disponibile.")
    return int(row["id"])


def calcola_risultato(p: PartitaCreate) -> tuple[str, int, int]:
    """Determina il vincitore (1°) e assegna i punti ATP ufficiali al 1° e 2°."""
    p.giocatore_a = p.giocatore_a.strip()
    p.giocatore_b = p.giocatore_b.strip()

    if p.giocatore_a.lower() == p.giocatore_b.lower():
        raise HTTPException(
            status_code=400,
            detail="Giocatore A e Giocatore B devono essere diversi.",
        )

    if p.set1_a is None or p.set1_b is None:
        raise HTTPException(status_code=400, detail="Il punteggio del 1° set è obbligatorio.")
    if p.set1_a == p.set1_b:
        raise HTTPException(status_code=400, detail="Un set non può finire in parità.")

    punti_primo, punti_secondo = PUNTI_ATP_PER_CATEGORIA[p.categoria_atp]

    if p.max_set == 1:
        p.set2_a = None
        p.set2_b = None
        p.set3_a = None
        p.set3_b = None
        if p.set1_a > p.set1_b:
            return p.giocatore_a, punti_primo, punti_secondo
        return p.giocatore_b, punti_secondo, punti_primo

    if p.set2_a is None or p.set2_b is None:
        raise HTTPException(
            status_code=400,
            detail="Per partite da 3 set è obbligatorio inserire anche il 2° set.",
        )
    if p.set2_a == p.set2_b:
        raise HTTPException(status_code=400, detail="Un set non può finire in parità.")

    set_vinti_a = (1 if p.set1_a > p.set1_b else 0) + (1 if p.set2_a > p.set2_b else 0)
    set_vinti_b = 2 - set_vinti_a

    if set_vinti_a == 1 and set_vinti_b == 1:
        if p.set3_a is None or p.set3_b is None:
            raise HTTPException(
                status_code=400,
                detail="Sul risultato di 1 set pari è obbligatorio inserire il 3° set.",
            )
        if p.set3_a == p.set3_b:
            raise HTTPException(status_code=400, detail="Il 3° set non può finire in parità.")
        if p.set3_a > p.set3_b:
            set_vinti_a += 1
        else:
            set_vinti_b += 1
    else:
        p.set3_a = None
        p.set3_b = None

    if set_vinti_a > set_vinti_b:
        return p.giocatore_a, punti_primo, punti_secondo
    return p.giocatore_b, punti_secondo, punti_primo


def calcola_statistiche_partite(righe: list[dict]) -> dict:
    """Calcola partite, percentuale vittorie, set, game e punti ATP totali per giocatore."""
    stats = {}

    def assicura_giocatore(nome: str):
        if nome not in stats:
            stats[nome] = {
                "giocatore": nome,
                "partite_giocate": 0,
                "partite_vinte": 0,
                "percentuale_vittorie": 0.0,
                "punti_totali": 0,
                "set_vinti": 0,
                "set_persi": 0,
                "game_vinti": 0,
                "game_persi": 0,
            }

    for r in righe:
        a = r["giocatore_a"]
        b = r["giocatore_b"]
        assicura_giocatore(a)
        assicura_giocatore(b)

        stats[a]["partite_giocate"] += 1
        stats[b]["partite_giocate"] += 1

        stats[a]["punti_totali"] += r["punti_a"]
        stats[b]["punti_totali"] += r["punti_b"]

        if r["vincitore"] == a:
            stats[a]["partite_vinte"] += 1
        elif r["vincitore"] == b:
            stats[b]["partite_vinte"] += 1

        coppie_set = []
        if r["set1_a"] is not None and r["set1_b"] is not None:
            coppie_set.append((r["set1_a"], r["set1_b"]))
        if r.get("max_set", 3) == 3:
            if r["set2_a"] is not None and r["set2_b"] is not None:
                coppie_set.append((r["set2_a"], r["set2_b"]))
            if r["set3_a"] is not None and r["set3_b"] is not None:
                coppie_set.append((r["set3_a"], r["set3_b"]))

        for ga, gb in coppie_set:
            stats[a]["game_vinti"] += ga
            stats[a]["game_persi"] += gb
            stats[b]["game_vinti"] += gb
            stats[b]["game_persi"] += ga

            if ga > gb:
                stats[a]["set_vinti"] += 1
                stats[b]["set_persi"] += 1
            elif gb > ga:
                stats[b]["set_vinti"] += 1
                stats[a]["set_persi"] += 1

    for info in stats.values():
        if info["partite_giocate"] > 0:
            info["percentuale_vittorie"] = round(
                (info["partite_vinte"] / info["partite_giocate"]) * 100, 1
            )

    return stats


@app.get("/api/partite", response_model=list[PartitaOut])
def lista_partite(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(
                    _sql(
                        "SELECT * FROM partite WHERE campionato_id = %s ORDER BY data_partita DESC, id DESC"
                    ),
                    (campionato_id,),
                )
            else:
                cur.execute("SELECT * FROM partite ORDER BY data_partita DESC, id DESC")
            righe = cur.fetchall()
    return [dict(r) for r in righe]


@app.get("/api/statistiche")
def ottieni_statistiche(campionato_id: Optional[int] = Query(default=None)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            if campionato_id is not None:
                cur.execute(
                    _sql("SELECT * FROM partite WHERE campionato_id = %s"),
                    (campionato_id,),
                )
            else:
                cur.execute("SELECT * FROM partite")
            righe = cur.fetchall()
    return calcola_statistiche_partite([dict(r) for r in righe])


@app.post("/api/partite", response_model=PartitaOut, status_code=status.HTTP_201_CREATED)
def crea_partita(partita: PartitaCreate):
    vincitore, punti_a, punti_b = calcola_risultato(partita)

    with get_connection() as conn:
        with conn.cursor() as cur:
            campionato_id = _risolvi_campionato_id(cur, partita.campionato_id)
            params = (
                campionato_id,
                partita.data_partita,
                partita.giocatore_a,
                partita.giocatore_b,
                partita.categoria_atp,
                partita.superficie,
                partita.max_set,
                partita.set1_a,
                partita.set1_b,
                partita.set2_a,
                partita.set2_b,
                partita.set3_a,
                partita.set3_b,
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
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    params,
                )
                riga = cur.fetchone()
            else:
                cur.execute(
                    _sql(
                        """
                        INSERT INTO partite (
                            campionato_id, data_partita, giocatore_a, giocatore_b,
                            categoria_atp, superficie, max_set,
                            set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                            vincitore, punti_a, punti_b
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """
                    ),
                    params,
                )
                nuovo_id = cur.lastrowid
                cur.execute("SELECT * FROM partite WHERE id = ?", (nuovo_id,))
                riga = cur.fetchone()
        conn.commit()

    return dict(riga)


@app.put("/api/partite/{partita_id}", response_model=PartitaOut)
def aggiorna_partita(partita_id: int, partita: PartitaCreate):
    vincitore, punti_a, punti_b = calcola_risultato(partita)

    with get_connection() as conn:
        with conn.cursor() as cur:
            campionato_id = _risolvi_campionato_id(cur, partita.campionato_id)
            params = (
                campionato_id,
                partita.data_partita,
                partita.giocatore_a,
                partita.giocatore_b,
                partita.categoria_atp,
                partita.superficie,
                partita.max_set,
                partita.set1_a,
                partita.set1_b,
                partita.set2_a,
                partita.set2_b,
                partita.set3_a,
                partita.set3_b,
                vincitore,
                punti_a,
                punti_b,
                partita_id,
            )

            if _usa_postgres():
                cur.execute(
                    """
                    UPDATE partite
                    SET campionato_id = %s,
                        data_partita = %s,
                        giocatore_a = %s,
                        giocatore_b = %s,
                        categoria_atp = %s,
                        superficie = %s,
                        max_set = %s,
                        set1_a = %s,
                        set1_b = %s,
                        set2_a = %s,
                        set2_b = %s,
                        set3_a = %s,
                        set3_b = %s,
                        vincitore = %s,
                        punti_a = %s,
                        punti_b = %s
                    WHERE id = %s
                    RETURNING *
                    """,
                    params,
                )
                riga = cur.fetchone()
            else:
                cur.execute(
                    _sql(
                        """
                        UPDATE partite
                        SET campionato_id = %s,
                            data_partita = %s,
                            giocatore_a = %s,
                            giocatore_b = %s,
                            categoria_atp = %s,
                            superficie = %s,
                            max_set = %s,
                            set1_a = %s,
                            set1_b = %s,
                            set2_a = %s,
                            set2_b = %s,
                            set3_a = %s,
                            set3_b = %s,
                            vincitore = %s,
                            punti_a = %s,
                            punti_b = %s
                        WHERE id = %s
                        """
                    ),
                    params,
                )
                if cur.rowcount == 0:
                    conn.commit()
                    raise HTTPException(status_code=404, detail="Partita non trovata")
                cur.execute("SELECT * FROM partite WHERE id = ?", (partita_id,))
                riga = cur.fetchone()
        conn.commit()

    if riga is None:
        raise HTTPException(status_code=404, detail="Partita non trovata")
    return dict(riga)


@app.delete("/api/partite/{partita_id}", status_code=status.HTTP_204_NO_CONTENT)
def elimina_partita(partita_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(_sql("DELETE FROM partite WHERE id = %s"), (partita_id,))
            eliminati = cur.rowcount
        conn.commit()

    if eliminati == 0:
        raise HTTPException(status_code=404, detail="Partita non trovata")
    return None