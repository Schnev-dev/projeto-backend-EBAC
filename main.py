#API de livros
#endpoint
#POST - Adicionar novo livro
#GET -Buscar os dados dos livros
#PUT - Atualizar os dados de um livro
#DELETE - Remover um livro

from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from typing import Optional
import secrets
import os

import redis
import json
from fastapi import BackgroundTasks
from tasks import somar, fatorial
from celery_app import REDIS_HOST, celery_app
from celery.result import AsyncResult


from sqlalchemy import create_engine, Column, Integer, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session

import asyncio

from dotenv import load_dotenv
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = os.getenv("REDIS_PORT", "6379")

redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=0,
    decode_responses=True,
)

app = FastAPI(
title="API de Livros",
description="API para gerenciar livros",version="1.0.0" ,
contact={
    "name": "Schnev Thompson",
    "email": "schnevthompson@proton.me"
}
)

MEU_USARIO = os.getenv("MEU_USARIO")
MINHA_SENHA = os.getenv("MINHA_SENHA")

security = HTTPBasic()

meus_livrozinhos = {}

class LivroDB(Base):
    __tablename__ = "Livros"

    id = Column(Integer, primary_key=True, index=True)
    nome_livro = Column(String, index=True)
    author_livro = Column(String, index=True)
    ano_livro = Column(Integer)
class Livro(BaseModel):
    nome_livro: str
    author_livro: str
    ano_livro: int

Base.metadata.create_all(bind=engine)

def salvar_livro_redis(livro_id: int, Livro:livro):
    redis_client.set(f"Livro{livro_id}", json.dumps(Livro.dict()))

def deletar_livro_redis(livro_id: int):
    redis_client.delete(f"Livro{livro_id}")

def sessao_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def authenticar_meu_usarion(credentials: HTTPBasicCredentials = Depends(security)):
    is_correct_username = secrets.compare_digest(credentials.username, MEU_USARIO)
    is_correct_password = secrets.compare_digest(credentials.password, MINHA_SENHA)

    if not (is_correct_username and is_correct_password):
        raise HTTPException(
            status_code=401,
            detail="Usario ou senha incorretos.",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials

@app.post("/calcular/soma")
def calcular_soma(a: int, b: int):
   tarefa = somar.delay(a, b)
   redis_client.lpush("tarefas_ids", tarefa.id)
   redis_client.ltrim("tarefas_ids", 0, 49)
   return {
        "task_id": tarefa.id,
        "message": "Tarefa de soma enviada paa execução."
   }

@app.post("/calcula/fatorial")
def calcular_fatorial(n: int):
    tarefa = fatorial.delay(n)
    redis_client.lpush("tarefas_ids", tarefa.id)
    redis_client.ltrim("tarefas_ids", 0, 49)
    return {
        "task_id": tarefa.id,
        "message": "Tarefa de fatorial enviada paa execução."
    }

@app.get("/tarefas/recentes")
def listar_tarefas_recentes():
    ids = redis_client.lrange("tarefas_ids", 0, -1)
    tarefas = []
    for task_id in ids:
        resultado = AsyncResult(task_id, app=celery_app)
        tarefas.append({
            "task_id": task_id,
            "status": resultado.status,
            "resultado": resultado.result if resultado.successful() else None
        })
    return {
        "tarefas": tarefas
    }

@app.get("/debug/redis")
def ver_livros_redis():
    chaves = redis_client.keys("Livro*")
    livros = []
    for chave in chaves:
        valor = redis_client.get(chave)
        ttl = redis_client.ttl(chave)

        livros.append({
            "chave": chave,
            "valor": json.loads(valor),
            "ttl": ttl
        })
    return livros

    
@app.get("/livros")
async def get_livros(
    page: int = 1, 
    limit: int = 10, 
    db: Session = Depends(sessao_db), 
    credentials: HTTPBasicCredentials = Depends(authenticar_meu_usarion)
    ):

    if page < 1 or limit < 1:
        raise HTTPException(status_code=400, detail="Página e limit devem ser maiores que zero.")

    livros = db.query(LivroDB).offset((page-1)*limit).limit(limit).all()
    if not livros:
        return {"message": "Nao existe nenhum livro!"}

    cache_key = f"livros:page={page}&&limit={limit}"
    cached = redis_client.get(cache_key)  

    if cached:
       return json.loads(cached)

    livros = db.query(LivroDB).offset((page-1)*limit).limit(limit).all()

    if not livros:
        return {"message": "Nao existe nenhum livro!"}
    total_livros = db.query(LivroDB).count()

    resposta = {
        "page": page,
        "limit": limit,
        "total_livros": total_livros,
        "livros": [
            {
                "id": livro.id,
                "nome_livro": livro.nome_livro,
                "author_livro": livro.author_livro,
                "ano_livro": livro.ano_livro
            } for livro in livros
        ]
    }

    # Salvar no cache
    redis_client.setex(cache_key, 30, json.dumps(resposta))
    return resposta


@app.post("/adicionar_livro")
async def post_livro(livro: Livro, db: Session = Depends(sessao_db), credentials: HTTPBasicCredentials = Depends(authenticar_meu_usarion)):
    db_livro = db.query(LivroDB).filter(LivroDB.nome_livro == livro.nome_livro, LivroDB.author_livro == livro.author_livro).first()
    if db_livro:
        raise HTTPException(status_code=400, detail="Esse Livro já existe meu parceiro!")
    novo_livro = LivroDB(nome_livro=livro.nome_livro, author_livro=livro.author_livro, ano_livro=livro.ano_livro)
    db.add(novo_livro)
    db.commit()
    db.refresh(novo_livro)

    salvar_livro_redis(novo_livro.id, livro)
    return {"message": "Livro adicionado com sucesso!"}

@app.put("/atualizar/{id_livro}")
async def put_livro(id_livro: int, livro: Livro,db: Session = Depends(sessao_db), credentials: HTTPBasicCredentials = Depends(authenticar_meu_usarion)):
    db_livro = db.query(LivroDB).filter(LivroDB.id == id_livro).first()
    if not db_livro:
        raise HTTPException(status_code=404, detail="Este livro não foi encontrado.")
    db_livro.nome_livro = livro.nome_livro
    db_livro.author_livro = livro.author_livro
    db_livro.ano_livro = livro.ano_livro
    db.commit() 
    db.refresh(db_livro)
    
    return {"message": "Livro atualizado com sucesso!"}

@app.delete("/remover/{id_livro}")
async def delete_livro(id_livro: int, db: Session = Depends(sessao_db), credentials: HTTPBasicCredentials = Depends(authenticar_meu_usarion)):
    db_livro = db.query(LivroDB).filter(LivroDB.id == id_livro).first()
    if not db_livro:
        raise HTTPException(status_code=404, detail="Este livro não foi encontrado.")
    db.delete(db_livro)
    db.commit()

    deletar_livro_redis(id_livro)
    return {"message": "Livro removido com sucesso!"}
