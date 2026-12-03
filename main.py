import os
from contextlib import asynccontextmanager
from typing import Optional

import psycopg
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel, Field


DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = "tennis.db"

CREATE_PARTITE_PG = """
CREATE TABLE IF NOT EXISTS partite (
    id SERIAL PRIMARY KEY,
    data_partita TEXT NOT NULL,
    giocatore_a TEXT NOT NULL,
    giocatore_b TEXT NOT NULL,
    set1_a INTEGER NOT NULL,
    set1_b INTEGER NOT NULL,
    set2_a INTEGER NOT NULL,
    set2_b INTEGER NOT NULL,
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
    data_partita TEXT NOT NULL,
    giocatore_a TEXT NOT NULL,
    giocatore_b TEXT NOT NULL,
    set1_a INTEGER NOT NULL,
    set1_b INTEGER NOT NULL,
    set2_a INTEGER NOT NULL,
    set2_b INTEGER NOT NULL,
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
                cur.execute(CREATE_PARTITE_PG)
                cur.execute(CREATE_GIOCATORI_PG)
            else:
                cur.execute(CREATE_PARTITE_SQLITE)
                cur.execute(CREATE_GIOCATORI_SQLITE)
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


class PartitaCreate(BaseModel):
    data_partita: str = Field(..., min_length=10, max_length=10)  # YYYY-MM-DD
    giocatore_a: str = Field(..., min_length=1, max_length=120)
    giocatore_b: str = Field(..., min_length=1, max_length=120)
    set1_a: int = Field(..., ge=0, le=7)
    set1_b: int = Field(..., ge=0, le=7)
    set2_a: int = Field(..., ge=0, le=7)
    set2_b: int = Field(..., ge=0, le=7)
    set3_a: Optional[int] = Field(default=None, ge=0, le=15)
    set3_b: Optional[int] = Field(default=None, ge=0, le=15)


class PartitaOut(PartitaCreate):
    id: int
    vincitore: str
    punti_a: int
    punti_b: int


def calcola_risultato(p: PartitaCreate) -> tuple[str, int, int]:
    """Calcola i set vinti, determina il vincitore e assegna i punti (3-0 o 2-1)."""
    p.giocatore_a = p.giocatore_a.strip()
    p.giocatore_b = p.giocatore_b.strip()

    if p.giocatore_a.lower() == p.giocatore_b.lower():
        raise HTTPException(
            status_code=400,
            detail="Giocatore A e Giocatore B devono essere diversi.",
        )

    if p.set1_a == p.set1_b or p.set2_a == p.set2_b:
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

    if set_vinti_a == 2 and set_vinti_b == 0:
        return p.giocatore_a, 3, 0
    if set_vinti_b == 2 and set_vinti_a == 0:
        return p.giocatore_b, 0, 3
    if set_vinti_a == 2 and set_vinti_b == 1:
        return p.giocatore_a, 2, 1
    return p.giocatore_b, 1, 2


def calcola_statistiche_partite(righe: list[dict]) -> dict:
    """Calcola partite, percentuale vittorie, set, game e punti totali per giocatore."""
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

        coppie_set = [
            (r["set1_a"], r["set1_b"]),
            (r["set2_a"], r["set2_b"]),
        ]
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
def lista_partite():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM partite ORDER BY data_partita DESC, id DESC")
            righe = cur.fetchall()
    return [dict(r) for r in righe]


@app.get("/api/statistiche")
def ottieni_statistiche():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM partite")
            righe = cur.fetchall()
    return calcola_statistiche_partite([dict(r) for r in righe])


@app.post("/api/partite", response_model=PartitaOut, status_code=status.HTTP_201_CREATED)
def crea_partita(partita: PartitaCreate):
    vincitore, punti_a, punti_b = calcola_risultato(partita)
    params = (
        partita.data_partita,
        partita.giocatore_a,
        partita.giocatore_b,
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

    with get_connection() as conn:
        with conn.cursor() as cur:
            if _usa_postgres():
                cur.execute(
                    """
                    INSERT INTO partite (
                        data_partita, giocatore_a, giocatore_b,
                        set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                        vincitore, punti_a, punti_b
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                            data_partita, giocatore_a, giocatore_b,
                            set1_a, set1_b, set2_a, set2_b, set3_a, set3_b,
                            vincitore, punti_a, punti_b
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
    params = (
        partita.data_partita,
        partita.giocatore_a,
        partita.giocatore_b,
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

    with get_connection() as conn:
        with conn.cursor() as cur:
            if _usa_postgres():
                cur.execute(
                    """
                    UPDATE partite
                    SET data_partita = %s,
                        giocatore_a = %s,
                        giocatore_b = %s,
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
                        SET data_partita = %s,
                            giocatore_a = %s,
                            giocatore_b = %s,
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