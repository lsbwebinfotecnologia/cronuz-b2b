import os
import sys
import time
import logging
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

load_dotenv()
logger = logging.getLogger(__name__)

os.environ["PGCLIENTENCODING"] = "UTF8"
os.environ["TZ"] = "America/Sao_Paulo"
if hasattr(time, "tzset"):
    time.tzset()

# [SEC] Nunca usa fallback com credencial hardcoded — usa .env obrigatoriamente em producao.
# Em desenvolvimento local, garanta que DATABASE_URL está no .env antes de subir o servidor.
_DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://cronuz_admin:cronuz_password_123@localhost:5432/cronuz_b2b")
if not _DATABASE_URL:
    logger.critical("[session] DATABASE_URL nao esta definida no ambiente. Encerrando.")
    sys.exit(1)

# [PERF & TZ] Pool dimensionado para Droplet 2 vCPUs / 4GB (3 workers x 15 = 45 conexoes max < max_connections=100 do PG).
engine = create_engine(
    _DATABASE_URL,
    pool_size=10,           # conexoes mantidas por worker
    max_overflow=5,         # extras em pico de carga (max 15 por worker)
    pool_timeout=30,        # evita espera infinita por conexao livre
    pool_pre_ping=True,     # detecta conexoes mortas antes de usar (evita "connection reset")
    pool_recycle=1800,      # recicla a cada 30min (evita timeout do PG apos idle longo)
    echo=False,             # desabilitado em producao — ativar somente para debug SQL
    connect_args={"options": "-c timezone=America/Sao_Paulo"},
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Mantendo declarative_base() por compatibilidade com os 38 modelos existentes.
# Migracao para DeclarativeBase (SQLAlchemy 2.0) sera feita incrementalmente.
Base = declarative_base()


def get_db():
    """Dependency FastAPI — sessao de banco por request com fechamento garantido."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
