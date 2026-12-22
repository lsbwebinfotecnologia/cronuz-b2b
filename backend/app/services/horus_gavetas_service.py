"""
horus_gavetas_service.py
------------------------
Serviço compartilhado (fonte única da verdade) para integração direta entre:
  - Módulo de Inventário (Carga de Catálogo Horus Direct + Envio de Gavetas Pós-Inventário)
  - Módulo de Endereçamento Multi-Endereço (Vínculo Direto Cronuz <-> Horus ITENS_LOCAL.NOM_GAVETA)

ARQUITETURA HORUS ERP (SQL Server):
  - Tabela de Gavetas/Prateleiras: ITENS_LOCAL
      PK: (COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_ITEM)
      FK: COD_ITEM -> ITENS_ESTOQUE_GERAL(COD_ITEM)
      FK: (COD_EMPRESA, COD_FILIAL, COD_LOCAL) -> LOCAL_ESTOQUE_GERAL(COD_EMPRESA, COD_FILIAL, COD_LOCAL)
      Colunas: COD_GAVETA (int sequencial por local), NOM_GAVETA (varchar(50)), NOM_USU (varchar(20)), DAT_ULT_ATL (datetime)
  - Por limitação da PK do Horus, existe apenas 1 NOM_GAVETA por (Empresa, Filial, Local, Item).
  - No Cronuz (prd_product_address), suportamos N endereços por produto com quantidade distribuída
    (ex.: 1 un. na VITRINE + 5 un. na ESTANTE-A) e exatamente 1 marcado com is_default=True,
    que é o endereço adotado como padrão para gravar em ITENS_LOCAL.NOM_GAVETA no Horus.
"""
import logging
import re
from datetime import datetime
from typing import Any, Callable, Dict, Generator, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.integrators.horus_sql_client import HorusSQLClient, HorusSQLConfigError
from app.models.company_settings import CompanySettings
from app.models.product_address import ProductAddress
from app.models.seller_branch import SellerBranch

logger = logging.getLogger("cronuz.horus_gavetas")


def _clean_text(raw: Optional[Any], max_len: int) -> str:
    if raw is None:
        return ""
    return str(raw).replace("\x00", "").strip()[:max_len]


def normalize_isbn(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = str(raw).replace("\x00", "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.replace("-", "").replace(" ", "").strip()


def normalize_gaveta(raw: Optional[str]) -> str:
    """Regra 11: Dados enviados ao Horus ERP sempre em CAIXA ALTA e limitados a 50 chars (varchar(50))."""
    if not raw:
        return ""
    return str(raw).replace("\x00", "").strip().upper()[:50]


def split_horus_gaveta_string(raw: Optional[str]) -> List[str]:
    """
    Divide uma string de gaveta do Horus no formato 'GAVETA1 | GAVETA2' em lista limpa,
    normalizada em CAIXA ALTA e sem duplicidades preservando a ordem.
    """
    if not raw:
        return []
    parts: List[str] = []
    seen = set()
    for token in str(raw).replace("\x00", "").split("|"):
        clean = token.strip().upper()[:50]
        if clean and clean not in seen:
            seen.add(clean)
            parts.append(clean)
    return parts


def format_horus_gaveta_list(addresses: List[str], max_len: int = 50) -> str:
    """
    Concatena múltiplas gavetas no padrão oficial 'GAVETA1 | GAVETA2 ...' em CAIXA ALTA,
    sem duplicidades e respeitando o limite físico de 50 caracteres de ITENS_LOCAL.NOM_GAVETA.
    """
    ordered: List[str] = []
    seen = set()
    for raw in addresses or []:
        for part in split_horus_gaveta_string(raw):
            if part not in seen:
                seen.add(part)
                ordered.append(part)

    if not ordered:
        return ""

    result = ordered[0][:max_len]
    for extra in ordered[1:]:
        candidate = f"{result} | {extra}"
        if len(candidate) <= max_len:
            result = candidate
        else:
            break
    return result


def get_horus_direct_status(db: Session, company_id: int) -> Dict[str, Any]:
    """Retorna se o seller tem Horus SQL Direct habilitado e configurado + lista de filiais ativas."""
    settings = (
        db.query(CompanySettings)
        .filter(CompanySettings.company_id == company_id)
        .first()
    )
    enabled = bool(
        settings
        and settings.horus_sql_enabled
        and settings.horus_sql_host
        and settings.horus_sql_database
        and settings.horus_sql_username
        and settings.horus_sql_password
    )
    branches = (
        db.query(SellerBranch)
        .filter(SellerBranch.company_id == company_id, SellerBranch.active == True)
        .order_by(SellerBranch.id.asc())
        .all()
    )

    branch_list = []
    for b in branches:
        locals_list: List[str] = []
        if isinstance(b.cod_local_estoque, list):
            for l in b.cod_local_estoque:
                ls = str(l).strip()
                if ls and ls not in locals_list:
                    locals_list.append(ls)
        if b.cod_local:
            ls = str(b.cod_local).strip()
            if ls and ls not in locals_list:
                locals_list.insert(0, ls)
        branch_list.append({
            "id": b.id,
            "nome": b.nome,
            "cod_empresa": str(b.cod_empresa),
            "cod_filial": str(b.cod_filial),
            "cod_local": b.cod_local,
            "cod_local_estoque": locals_list,
            "active": b.active,
        })

    return {
        "horus_sql_enabled": enabled,
        "horus_sql_database": settings.horus_sql_database if (settings and enabled) else None,
        "branches": branch_list,
    }


def resolve_branch_and_local(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: Optional[str],
    require_local: bool = True,
) -> Tuple[SellerBranch, int, int, Optional[int]]:
    """Valida a filial do seller e resolve (cod_empresa, cod_filial, cod_local) inteiros para o Horus."""
    branch = (
        db.query(SellerBranch)
        .filter(SellerBranch.id == branch_id, SellerBranch.company_id == company_id)
        .first()
    )
    if not branch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Filial #{branch_id} não encontrada ou não pertence à empresa.",
        )

    raw_emp = str(branch.cod_empresa or "").strip()
    raw_fil = str(branch.cod_filial or "").strip()
    if not raw_emp.isdigit() or not raw_fil.isdigit():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Filial '{branch.nome}' possui cod_empresa ('{raw_emp}') ou cod_filial ('{raw_fil}') não numérico. Ajuste em Logística > Filiais.",
        )

    chosen_local = (cod_local_estoque or "").strip()
    if not chosen_local:
        if branch.cod_local and str(branch.cod_local).strip():
            chosen_local = str(branch.cod_local).strip()
        elif isinstance(branch.cod_local_estoque, list) and len(branch.cod_local_estoque) > 0:
            chosen_local = str(branch.cod_local_estoque[0]).strip()

    if require_local and not chosen_local:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Local de Estoque obrigatório para integração de Gavetas no Horus. "
                f"Selecione o local ou configure-o na filial '{branch.nome}' em Logística > Filiais."
            ),
        )

    cod_local_int: Optional[int] = None
    if chosen_local:
        digits_local = re.sub(r"\D", "", chosen_local)
        if not digits_local:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Código de Local de Estoque inválido ('{chosen_local}'). Informe um código numérico de local do Horus.",
            )
        cod_local_int = int(digits_local)

    return branch, int(raw_emp), int(raw_fil), cod_local_int


def ensure_default_address_invariant(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: Optional[str],
    isbn: str,
    preferred_id: Optional[int] = None,
) -> Optional[ProductAddress]:
    """
    Garante que para cada (company_id, branch_id, cod_local_estoque, isbn) exista
    EXATAMENTE UM registro com is_default = True.
    - Se preferred_id for informado, promove-o a padrão e desmarca os demais irmãos.
    - Caso contrário, se nenhum irmão estiver marcado como padrão, escolhe o de maior
      quantidade (desempate: mais recente / menor id).
    Retorna o registro padrão resultante (ou None se o grupo estiver vazio).
    """
    clean_local = (cod_local_estoque or "").strip()
    siblings = (
        db.query(ProductAddress)
        .filter(
            ProductAddress.company_id == company_id,
            ProductAddress.branch_id == branch_id,
            func.coalesce(ProductAddress.cod_local_estoque, "") == clean_local,
            ProductAddress.isbn == isbn,
        )
        .order_by(
            ProductAddress.quantity.desc(),
            ProductAddress.updated_at.desc(),
            ProductAddress.id.asc(),
        )
        .all()
    )
    if not siblings:
        return None

    chosen: Optional[ProductAddress] = None
    if preferred_id is not None:
        for s in siblings:
            if s.id == preferred_id:
                chosen = s
                break

    if chosen is None:
        current_defaults = [s for s in siblings if s.is_default]
        if current_defaults:
            chosen = current_defaults[0]
        else:
            chosen = siblings[0]

    for s in siblings:
        should_be_default = (s.id == chosen.id)
        if bool(s.is_default) != should_be_default:
            s.is_default = should_be_default

    return chosen


def count_horus_catalog_items(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: Optional[str],
    only_with_stock: bool = False,
) -> Tuple[int, SellerBranch, int, int, int]:
    """
    Valida a filial/local no Horus e retorna a contagem exata de itens elegíveis
    para alimentar a barra de progresso (0% -> 100%) antes da carga em lotes.
    """
    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, branch_id, cod_local_estoque, require_local=True
    )

    try:
        client = HorusSQLClient(db, company_id)
    except HorusSQLConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Horus Direct não disponível para esta empresa: {str(exc)}",
        )

    conn = None
    try:
        conn = client.create_dedicated_connection(autocommit=True, timeout=120)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT TOP 1 COD_LOCAL, NOM_LOCAL
                FROM LOCAL_ESTOQUE_GERAL WITH (NOLOCK)
                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                """,
                (cod_emp, cod_fil, cod_loc),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Local de Estoque #{cod_loc} não encontrado para "
                        f"Empresa {cod_emp} / Filial {cod_fil} ('{branch.nome}'). "
                        "Verifique o cadastro em Logística > Filiais."
                    ),
                )

            if only_with_stock:
                cur.execute(
                    """
                    SELECT COUNT(*) AS TOTAL
                    FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
                    INNER JOIN (
                        SELECT COD_ITEM
                        FROM TABELA_SALDO_ITENS WITH (NOLOCK)
                        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                        GROUP BY COD_ITEM
                        HAVING SUM(ISNULL(SALDO_TOTAL, 0)) > 0
                    ) ST ON ST.COD_ITEM = I.COD_ITEM
                    WHERE (
                        (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                        OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
                    )
                    """,
                    (cod_emp, cod_fil, cod_loc),
                )
            else:
                cur.execute(
                    """
                    SELECT COUNT(*) AS TOTAL
                    FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
                    WHERE ISNULL(I.STA_ATIVO, 'S') <> 'N'
                      AND (
                        (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                        OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
                      )
                    """
                )
            row = cur.fetchone()
            total = int((row or {}).get("TOTAL") or 0)
            return total, branch, cod_emp, cod_fil, int(cod_loc)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(f"[HorusGavetas] Falha ao contar catálogo Horus (company={company_id}): {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Falha ao consultar o catálogo Horus: {str(exc)}",
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def fetch_horus_catalog_chunk_keyset(
    conn,
    cod_emp: int,
    cod_fil: int,
    cod_loc: int,
    only_with_stock: bool,
    last_cod_item: int,
    batch_size: int = 5000,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """
    Lê exatamente 1 lote seguro (TOP N com keyset I.COD_ITEM > last_cod_item) do Horus.
    Evita cursores gigantes abertos, suporta 200k-500k+ itens com baixa memória e alta estabilidade.
    Retorna: (parsed_items, raw_row_count, new_last_cod_item).
    """
    safe_limit = max(100, min(int(batch_size), 10000))
    # IMPORTANTE: CAST(... AS NVARCHAR(...)) força o SQL Server a enviar strings em UTF-16LE,
    # evitando UnicodeDecodeError ('charmap' codec can't decode byte 0x81/0x8d/etc.) no pytds!
    if only_with_stock:
        sql = f"""
            SELECT TOP {safe_limit}
                I.COD_ITEM,
                CAST(COALESCE(
                    NULLIF(LTRIM(RTRIM(I.COD_BARRA_ITEM)), ''),
                    NULLIF(LTRIM(RTRIM(I.COD_ISBN_ITEM)), '')
                ) AS NVARCHAR(60)) AS ISBN,
                CAST(ISNULL(I.NOM_ITEM, '') AS NVARCHAR(255)) AS TITULO,
                CAST(ISNULL(E.NOM_EDITORA, '') AS NVARCHAR(255)) AS EDITORA,
                CAST(ISNULL(G.NOM_GENERO, '') AS NVARCHAR(100)) AS CATEGORIA,
                CAST(ISNULL(IL.NOM_GAVETA, '') AS NVARCHAR(50)) AS GAVETA
            FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
            INNER JOIN (
                SELECT COD_ITEM
                FROM TABELA_SALDO_ITENS WITH (NOLOCK)
                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                GROUP BY COD_ITEM
                HAVING SUM(ISNULL(SALDO_TOTAL, 0)) > 0
            ) ST ON ST.COD_ITEM = I.COD_ITEM
            LEFT JOIN EDITORA E WITH (NOLOCK)
                ON E.COD_EDITORA = I.COD_EDITORA
            LEFT JOIN TABELA_GENERO G WITH (NOLOCK)
                ON G.COD_GENERO = I.COD_GENERO
            LEFT JOIN ITENS_LOCAL IL WITH (NOLOCK)
                ON IL.COD_EMPRESA = %s
               AND IL.COD_FILIAL = %s
               AND IL.COD_LOCAL = %s
               AND IL.COD_ITEM = I.COD_ITEM
            WHERE I.COD_ITEM > %s
              AND (
                (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
              )
            ORDER BY I.COD_ITEM ASC
        """
        params = (cod_emp, cod_fil, cod_loc, cod_emp, cod_fil, cod_loc, last_cod_item)
    else:
        sql = f"""
            SELECT TOP {safe_limit}
                I.COD_ITEM,
                CAST(COALESCE(
                    NULLIF(LTRIM(RTRIM(I.COD_BARRA_ITEM)), ''),
                    NULLIF(LTRIM(RTRIM(I.COD_ISBN_ITEM)), '')
                ) AS NVARCHAR(60)) AS ISBN,
                CAST(ISNULL(I.NOM_ITEM, '') AS NVARCHAR(255)) AS TITULO,
                CAST(ISNULL(E.NOM_EDITORA, '') AS NVARCHAR(255)) AS EDITORA,
                CAST(ISNULL(G.NOM_GENERO, '') AS NVARCHAR(100)) AS CATEGORIA,
                CAST(ISNULL(IL.NOM_GAVETA, '') AS NVARCHAR(50)) AS GAVETA
            FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
            LEFT JOIN EDITORA E WITH (NOLOCK)
                ON E.COD_EDITORA = I.COD_EDITORA
            LEFT JOIN TABELA_GENERO G WITH (NOLOCK)
                ON G.COD_GENERO = I.COD_GENERO
            LEFT JOIN ITENS_LOCAL IL WITH (NOLOCK)
                ON IL.COD_EMPRESA = %s
               AND IL.COD_FILIAL = %s
               AND IL.COD_LOCAL = %s
               AND IL.COD_ITEM = I.COD_ITEM
            WHERE I.COD_ITEM > %s
              AND ISNULL(I.STA_ATIVO, 'S') <> 'N'
              AND (
                (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
              )
            ORDER BY I.COD_ITEM ASC
        """
        params = (cod_emp, cod_fil, cod_loc, last_cod_item)

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall() or []

    parsed: List[Dict[str, Any]] = []
    max_cod = last_cod_item
    for row in rows:
        ci = int(row.get("COD_ITEM") or 0)
        if ci > max_cod:
            max_cod = ci
        isbn = normalize_isbn(row.get("ISBN"))
        if not isbn:
            continue
        title = _clean_text(row.get("TITULO"), 255) or "Sem Título"
        pub = _clean_text(row.get("EDITORA"), 255) or None
        cat = _clean_text(row.get("CATEGORIA"), 100) or None
        gav = normalize_gaveta(row.get("GAVETA")) or None
        parsed.append({
            "horus_cod_item": str(ci),
            "isbn": isbn[:50],
            "title": title,
            "publisher": pub,
            "category": cat,
            "default_location": gav,
        })
    return parsed, len(rows), max_cod


def stream_horus_catalog_items(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: Optional[str],
    only_with_stock: bool = False,
    chunk_size: int = 5000,
) -> Generator[List[Dict[str, Any]], None, None]:
    """
    Faz streaming em lotes de `chunk_size` dos produtos do Horus SQL Direct:
      - ISBN (COD_BARRA_ITEM / COD_ISBN_ITEM)
      - COD_ITEM (horus_cod_item)
      - Título (NOM_ITEM)
      - Editora (EDITORA.NOM_EDITORA)
      - Categoria (TABELA_GENERO.NOM_GENERO)
      - Endereço / Gaveta (ITENS_LOCAL.NOM_GAVETA no local configurado da filial)
    Alta performance com baixo consumo de RAM mesmo para acervos de 300k+ títulos.
    """
    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, branch_id, cod_local_estoque, require_local=True
    )

    try:
        client = HorusSQLClient(db, company_id)
    except HorusSQLConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Horus Direct não disponível para esta empresa: {str(exc)}",
        )

    conn = None
    try:
        conn = client.create_dedicated_connection(autocommit=True, timeout=300)
        with conn.cursor() as cur:
            # Valida se o local existe no Horus
            cur.execute(
                """
                SELECT TOP 1 COD_LOCAL, NOM_LOCAL
                FROM LOCAL_ESTOQUE_GERAL WITH (NOLOCK)
                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                """,
                (cod_emp, cod_fil, cod_loc),
            )
            loc_row = cur.fetchone()
            if not loc_row:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Local de Estoque #{cod_loc} não encontrado no Horus para "
                        f"Empresa {cod_emp} / Filial {cod_fil} ('{branch.nome}'). "
                        "Verifique o cadastro em Logística > Filiais."
                    ),
                )

            if only_with_stock:
                sql = """
                    SELECT
                        I.COD_ITEM,
                        CAST(COALESCE(
                            NULLIF(LTRIM(RTRIM(I.COD_BARRA_ITEM)), ''),
                            NULLIF(LTRIM(RTRIM(I.COD_ISBN_ITEM)), '')
                        ) AS NVARCHAR(60)) AS ISBN,
                        CAST(ISNULL(I.NOM_ITEM, '') AS NVARCHAR(255)) AS TITULO,
                        CAST(ISNULL(E.NOM_EDITORA, '') AS NVARCHAR(255)) AS EDITORA,
                        CAST(ISNULL(G.NOM_GENERO, '') AS NVARCHAR(100)) AS CATEGORIA,
                        CAST(ISNULL(IL.NOM_GAVETA, '') AS NVARCHAR(50)) AS GAVETA
                    FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
                    INNER JOIN (
                        SELECT COD_ITEM
                        FROM TABELA_SALDO_ITENS WITH (NOLOCK)
                        WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                        GROUP BY COD_ITEM
                        HAVING SUM(ISNULL(SALDO_TOTAL, 0)) > 0
                    ) ST ON ST.COD_ITEM = I.COD_ITEM
                    LEFT JOIN EDITORA E WITH (NOLOCK)
                        ON E.COD_EDITORA = I.COD_EDITORA
                    LEFT JOIN TABELA_GENERO G WITH (NOLOCK)
                        ON G.COD_GENERO = I.COD_GENERO
                    LEFT JOIN ITENS_LOCAL IL WITH (NOLOCK)
                        ON IL.COD_EMPRESA = %s
                       AND IL.COD_FILIAL = %s
                       AND IL.COD_LOCAL = %s
                       AND IL.COD_ITEM = I.COD_ITEM
                    WHERE (
                        (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                        OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
                    )
                    ORDER BY I.COD_ITEM ASC
                """
                params = (cod_emp, cod_fil, cod_loc, cod_emp, cod_fil, cod_loc)
            else:
                sql = """
                    SELECT
                        I.COD_ITEM,
                        CAST(COALESCE(
                            NULLIF(LTRIM(RTRIM(I.COD_BARRA_ITEM)), ''),
                            NULLIF(LTRIM(RTRIM(I.COD_ISBN_ITEM)), '')
                        ) AS NVARCHAR(60)) AS ISBN,
                        CAST(ISNULL(I.NOM_ITEM, '') AS NVARCHAR(255)) AS TITULO,
                        CAST(ISNULL(E.NOM_EDITORA, '') AS NVARCHAR(255)) AS EDITORA,
                        CAST(ISNULL(G.NOM_GENERO, '') AS NVARCHAR(100)) AS CATEGORIA,
                        CAST(ISNULL(IL.NOM_GAVETA, '') AS NVARCHAR(50)) AS GAVETA
                    FROM ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
                    LEFT JOIN EDITORA E WITH (NOLOCK)
                        ON E.COD_EDITORA = I.COD_EDITORA
                    LEFT JOIN TABELA_GENERO G WITH (NOLOCK)
                        ON G.COD_GENERO = I.COD_GENERO
                    LEFT JOIN ITENS_LOCAL IL WITH (NOLOCK)
                        ON IL.COD_EMPRESA = %s
                       AND IL.COD_FILIAL = %s
                       AND IL.COD_LOCAL = %s
                       AND IL.COD_ITEM = I.COD_ITEM
                    WHERE ISNULL(I.STA_ATIVO, 'S') <> 'N'
                      AND (
                        (I.COD_BARRA_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_BARRA_ITEM)) <> '')
                        OR (I.COD_ISBN_ITEM IS NOT NULL AND LTRIM(RTRIM(I.COD_ISBN_ITEM)) <> '')
                      )
                    ORDER BY I.COD_ITEM ASC
                """
                params = (cod_emp, cod_fil, cod_loc)

            cur.execute(sql, params)
            while True:
                batch_rows = cur.fetchmany(chunk_size)
                if not batch_rows:
                    break
                parsed_chunk: List[Dict[str, Any]] = []
                for row in batch_rows:
                    isbn = normalize_isbn(row.get("ISBN"))
                    if not isbn:
                        continue
                    title = str(row.get("TITULO") or "Sem Título").strip()[:255]
                    pub = str(row.get("EDITORA") or "").strip()[:255] or None
                    cat = str(row.get("CATEGORIA") or "").strip()[:100] or None
                    gav = normalize_gaveta(row.get("GAVETA")) or None
                    parsed_chunk.append({
                        "horus_cod_item": str(row.get("COD_ITEM")),
                        "isbn": isbn[:50],
                        "title": title,
                        "publisher": pub,
                        "category": cat,
                        "default_location": gav,
                    })
                if parsed_chunk:
                    yield parsed_chunk
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(f"[HorusGavetas] Falha ao consultar catálogo Horus Direct (company={company_id}): {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Falha ao consultar o catálogo no Horus Direct (SQL Server): {str(exc)}",
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def fetch_horus_gavetas_for_local(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: str,
) -> List[Dict[str, Any]]:
    """
    Consulta no Horus SQL Server todos os itens que possuem NOM_GAVETA preenchido
    em ITENS_LOCAL para (COD_EMPRESA, COD_FILIAL, COD_LOCAL) da filial.
    Retorna também o SALDO_TOTAL do local para pré-preencher a quantidade no Cronuz.
    """
    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, branch_id, cod_local_estoque, require_local=True
    )

    try:
        client = HorusSQLClient(db, company_id)
    except HorusSQLConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Horus Direct não disponível para esta empresa: {str(exc)}",
        )

    conn = None
    try:
        conn = client.create_dedicated_connection(autocommit=True, timeout=180)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    IL.COD_ITEM,
                    CAST(ISNULL(IL.NOM_GAVETA, '') AS NVARCHAR(50)) AS GAVETA,
                    CAST(COALESCE(
                        NULLIF(LTRIM(RTRIM(I.COD_BARRA_ITEM)), ''),
                        NULLIF(LTRIM(RTRIM(I.COD_ISBN_ITEM)), '')
                    ) AS NVARCHAR(60)) AS ISBN,
                    CAST(ISNULL(I.NOM_ITEM, '') AS NVARCHAR(255)) AS TITULO,
                    ISNULL(ST.SALDO_TOTAL, 0) AS SALDO_LOCAL
                FROM ITENS_LOCAL IL WITH (NOLOCK)
                INNER JOIN ITENS_ESTOQUE_GERAL I WITH (NOLOCK)
                    ON I.COD_ITEM = IL.COD_ITEM
                LEFT JOIN (
                    SELECT COD_ITEM, SUM(ISNULL(SALDO_TOTAL, 0)) AS SALDO_TOTAL
                    FROM TABELA_SALDO_ITENS WITH (NOLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                    GROUP BY COD_ITEM
                ) ST ON ST.COD_ITEM = IL.COD_ITEM
                WHERE IL.COD_EMPRESA = %s
                  AND IL.COD_FILIAL = %s
                  AND IL.COD_LOCAL = %s
                  AND IL.NOM_GAVETA IS NOT NULL
                  AND LTRIM(RTRIM(IL.NOM_GAVETA)) <> ''
                """,
                (cod_emp, cod_fil, cod_loc, cod_emp, cod_fil, cod_loc),
            )
            results: List[Dict[str, Any]] = []
            while True:
                batch = cur.fetchmany(5000)
                if not batch:
                    break
                for row in batch:
                    isbn = normalize_isbn(row.get("ISBN"))
                    parts = split_horus_gaveta_string(row.get("GAVETA"))
                    if not isbn or not parts:
                        continue
                    qty_raw = row.get("SALDO_LOCAL") or 0
                    try:
                        qty_int = max(0, int(float(qty_raw)))
                    except Exception:
                        qty_int = 0
                    results.append({
                        "horus_cod_item": str(row.get("COD_ITEM")),
                        "isbn": isbn[:32],
                        "title": _clean_text(row.get("TITULO"), 255) or None,
                        "address": parts[0],
                        "addresses": parts,
                        "quantity": qty_int,
                    })
            return results
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(f"[HorusGavetas] Falha ao importar gavetas do Horus (company={company_id}): {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Falha ao consultar gavetas (ITENS_LOCAL) no Horus Direct: {str(exc)}",
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def push_gavetas_to_horus(
    db: Session,
    company_id: int,
    branch_id: int,
    cod_local_estoque: Optional[str],
    items: List[Dict[str, Any]],
    operator_user: str = "CRONUZ",
    horus_mode: str = "replace",
    on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Atualiza/Insere o campo NOM_GAVETA na tabela ITENS_LOCAL do Horus ERP (SQL Server)
    para (COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_ITEM).

    Cada item em `items` deve conter:
      - isbn: str
      - addresses: List[str] (ou address: str) — múltiplas gavetas serão concatenadas como 'GAVETA1 | GAVETA2'
      - horus_cod_item: Optional[str] (se informado e numérico, acelera lookup)

    `horus_mode`:
      - 'replace': substitui NOM_GAVETA no Horus pelas gavetas informadas ('GAV1 | GAV2')
      - 'append': lê o NOM_GAVETA já cadastrado no Horus e concatena sem duplicar ('GAV_HORUS | GAV1 | GAV2'),
                  retornando também prior_horus_gavetas_by_isbn para sincronização automática no Cronuz.

    Execução transacional segura (dedicada, autocommit=False) com chunks em lote.
    """
    clean_mode = (horus_mode or "replace").strip().lower()
    if clean_mode not in ("replace", "append"):
        clean_mode = "replace"

    if not items:
        return {
            "attempted": True,
            "mode": clean_mode,
            "updated": 0,
            "inserted": 0,
            "not_found": 0,
            "not_found_sample": [],
            "synced_isbns": [],
            "cod_item_by_isbn": {},
            "final_gaveta_by_isbn": {},
            "prior_horus_gavetas_by_isbn": {},
            "errors": [],
        }

    branch, cod_emp, cod_fil, cod_loc = resolve_branch_and_local(
        db, company_id, branch_id, cod_local_estoque, require_local=True
    )

    try:
        client = HorusSQLClient(db, company_id)
    except HorusSQLConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Horus Direct não disponível para sincronização de gavetas: {str(exc)}",
        )

    # Agrupa e deduplica gavetas por ISBN preservando a ordem (padrão/maior qtd primeiro)
    dedup_by_isbn: Dict[str, Dict[str, Any]] = {}
    for it in items:
        clean_isbn = normalize_isbn(it.get("isbn"))
        if not clean_isbn:
            continue
        raw_addrs = it.get("addresses")
        incoming_parts: List[str] = []
        if isinstance(raw_addrs, list):
            for a in raw_addrs:
                incoming_parts.extend(split_horus_gaveta_string(a))
        if it.get("address"):
            incoming_parts.extend(split_horus_gaveta_string(it.get("address")))

        # Deduplica mantendo ordem
        clean_parts: List[str] = []
        seen_p = set()
        for p in incoming_parts:
            if p not in seen_p:
                seen_p.add(p)
                clean_parts.append(p)
        if not clean_parts:
            continue

        raw_cod = str(it.get("horus_cod_item") or "").strip()
        cod_int = int(raw_cod) if raw_cod.isdigit() else None

        if clean_isbn not in dedup_by_isbn:
            dedup_by_isbn[clean_isbn] = {
                "isbn": clean_isbn,
                "addresses": clean_parts,
                "cod_item_hint": cod_int,
            }
        else:
            existing_list = dedup_by_isbn[clean_isbn]["addresses"]
            for p in clean_parts:
                if p not in existing_list:
                    existing_list.append(p)
            if cod_int is not None and dedup_by_isbn[clean_isbn]["cod_item_hint"] is None:
                dedup_by_isbn[clean_isbn]["cod_item_hint"] = cod_int

    if not dedup_by_isbn:
        return {
            "attempted": True,
            "mode": clean_mode,
            "updated": 0,
            "inserted": 0,
            "not_found": 0,
            "not_found_sample": [],
            "synced_isbns": [],
            "cod_item_by_isbn": {},
            "final_gaveta_by_isbn": {},
            "prior_horus_gavetas_by_isbn": {},
            "errors": [],
        }

    clean_user = (operator_user or "CRONUZ").strip().upper()[:20] or "CRONUZ"
    conn = None
    try:
        conn = client.create_dedicated_connection(autocommit=False, timeout=300)
        with conn.cursor() as cur:
            # 1. Valida existência do LOCAL_ESTOQUE_GERAL (integridade FK_ITENS_LOCAL_LOCAL_ESTOQUE1)
            cur.execute(
                """
                SELECT TOP 1 COD_LOCAL
                FROM LOCAL_ESTOQUE_GERAL WITH (NOLOCK)
                WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                """,
                (cod_emp, cod_fil, cod_loc),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Local de Estoque #{cod_loc} não cadastrado em LOCAL_ESTOQUE_GERAL no Horus "
                        f"para Empresa {cod_emp} / Filial {cod_fil} ('{branch.nome}')."
                    ),
                )

            def _emit(payload_prog: Dict[str, Any]) -> None:
                if on_progress is not None:
                    try:
                        on_progress(payload_prog)
                    except Exception:
                        pass

            # 2. Resolve COD_ITEM no Horus (primeiro valida hints numéricos, depois busca ISBNs restantes)
            resolved_cod_by_isbn: Dict[str, int] = {}
            hint_to_isbns: Dict[int, List[str]] = {}
            for isbn_k, payload in dedup_by_isbn.items():
                if payload["cod_item_hint"] is not None:
                    hint_to_isbns.setdefault(payload["cod_item_hint"], []).append(isbn_k)

            total_input_isbns = len(dedup_by_isbn)
            _emit({
                "stage": "resolving",
                "processed": 0,
                "total": total_input_isbns,
                "updated": 0,
                "inserted": 0,
                "not_found": 0,
            })

            hint_ids = list(hint_to_isbns.keys())
            for i in range(0, len(hint_ids), 400):
                chunk = hint_ids[i:i + 400]
                ph = ",".join(["%s"] * len(chunk))
                cur.execute(
                    f"SELECT COD_ITEM FROM ITENS_ESTOQUE_GERAL WITH (NOLOCK) WHERE COD_ITEM IN ({ph})",
                    tuple(chunk),
                )
                for row in cur.fetchall():
                    ci = int(row["COD_ITEM"])
                    for isbn_k in hint_to_isbns.get(ci, []):
                        resolved_cod_by_isbn[isbn_k] = ci
                _emit({
                    "stage": "resolving",
                    "processed": len(resolved_cod_by_isbn),
                    "total": total_input_isbns,
                    "updated": 0,
                    "inserted": 0,
                    "not_found": 0,
                })

            missing_isbns = [k for k in dedup_by_isbn.keys() if k not in resolved_cod_by_isbn]
            checked_missing = 0
            for i in range(0, len(missing_isbns), 300):
                chunk = missing_isbns[i:i + 300]
                ph = ",".join(["%s"] * len(chunk))
                cur.execute(
                    f"""
                    SELECT
                        COD_ITEM,
                        CAST(LTRIM(RTRIM(ISNULL(COD_BARRA_ITEM, ''))) AS NVARCHAR(60)) AS B1,
                        CAST(LTRIM(RTRIM(ISNULL(COD_ISBN_ITEM, ''))) AS NVARCHAR(60)) AS B2,
                        CAST(LTRIM(RTRIM(ISNULL(COD_BARRA_ITEM_ALT, ''))) AS NVARCHAR(60)) AS B3
                    FROM ITENS_ESTOQUE_GERAL WITH (NOLOCK)
                    WHERE LTRIM(RTRIM(COD_BARRA_ITEM)) IN ({ph})
                       OR LTRIM(RTRIM(COD_ISBN_ITEM)) IN ({ph})
                       OR LTRIM(RTRIM(COD_BARRA_ITEM_ALT)) IN ({ph})
                    """,
                    tuple(chunk) + tuple(chunk) + tuple(chunk),
                )
                for row in cur.fetchall():
                    ci = int(row["COD_ITEM"])
                    for field in ("B1", "B2", "B3"):
                        cand = normalize_isbn(row.get(field))
                        if cand and cand in dedup_by_isbn and cand not in resolved_cod_by_isbn:
                            resolved_cod_by_isbn[cand] = ci
                checked_missing += len(chunk)
                _emit({
                    "stage": "resolving",
                    "processed": min(total_input_isbns, len(resolved_cod_by_isbn) + checked_missing),
                    "total": total_input_isbns,
                    "updated": 0,
                    "inserted": 0,
                    "not_found": 0,
                })

            not_found_isbns = [k for k in dedup_by_isbn.keys() if k not in resolved_cod_by_isbn]

            # Agrupa por COD_ITEM final (caso dois ISBNs apontem para o mesmo COD_ITEM, unifica gavetas sem duplicar)
            target_by_cod_item: Dict[int, Dict[str, Any]] = {}
            for isbn_k, ci in resolved_cod_by_isbn.items():
                if ci not in target_by_cod_item:
                    target_by_cod_item[ci] = {
                        "isbns": [isbn_k],
                        "addresses": list(dedup_by_isbn[isbn_k]["addresses"]),
                    }
                else:
                    target_by_cod_item[ci]["isbns"].append(isbn_k)
                    for a in dedup_by_isbn[isbn_k]["addresses"]:
                        if a not in target_by_cod_item[ci]["addresses"]:
                            target_by_cod_item[ci]["addresses"].append(a)

            if not target_by_cod_item:
                conn.rollback()
                return {
                    "attempted": True,
                    "mode": clean_mode,
                    "updated": 0,
                    "inserted": 0,
                    "not_found": len(not_found_isbns),
                    "not_found_sample": not_found_isbns[:30],
                    "synced_isbns": [],
                    "cod_item_by_isbn": {},
                    "final_gaveta_by_isbn": {},
                    "prior_horus_gavetas_by_isbn": {},
                    "errors": [],
                }

            # 3. Consulta COD_ITEM existentes em ITENS_LOCAL já trazendo o NOM_GAVETA atual do Horus
            all_cod_items = list(target_by_cod_item.keys())
            existing_gaveta_by_cod: Dict[int, str] = {}
            for i in range(0, len(all_cod_items), 400):
                chunk = all_cod_items[i:i + 400]
                ph = ",".join(["%s"] * len(chunk))
                cur.execute(
                    f"""
                    SELECT COD_ITEM, CAST(ISNULL(NOM_GAVETA, '') AS NVARCHAR(50)) AS NOM_GAVETA
                    FROM ITENS_LOCAL WITH (NOLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                      AND COD_ITEM IN ({ph})
                    """,
                    (cod_emp, cod_fil, cod_loc) + tuple(chunk),
                )
                for row in cur.fetchall():
                    existing_gaveta_by_cod[int(row["COD_ITEM"])] = _clean_text(row.get("NOM_GAVETA"), 50)
                _emit({
                    "stage": "reading_horus",
                    "processed": min(len(all_cod_items), i + len(chunk)),
                    "total": len(all_cod_items),
                    "updated": 0,
                    "inserted": 0,
                    "not_found": len(not_found_isbns),
                })

            to_update = [ci for ci in all_cod_items if ci in existing_gaveta_by_cod]
            to_insert = [ci for ci in all_cod_items if ci not in existing_gaveta_by_cod]
            total_to_write = len(to_update) + len(to_insert)

            updated_count = 0
            inserted_count = 0
            final_gaveta_by_isbn: Dict[str, str] = {}
            prior_horus_gavetas_by_isbn: Dict[str, List[str]] = {}

            # 4. UPDATE em lotes de 200 (1 round-trip por lote + commit rápido sem travar o Horus)
            update_chunk_size = 200
            for i in range(0, len(to_update), update_chunk_size):
                chunk_cis = to_update[i:i + update_chunk_size]
                values_placeholders = []
                params_list: List[Any] = [clean_user]
                for ci in chunk_cis:
                    info = target_by_cod_item[ci]
                    incoming_list = info["addresses"]
                    prior_parts = split_horus_gaveta_string(existing_gaveta_by_cod.get(ci))

                    if clean_mode == "append" and prior_parts:
                        final_gaveta = format_horus_gaveta_list(prior_parts + incoming_list, max_len=50)
                    else:
                        final_gaveta = format_horus_gaveta_list(incoming_list, max_len=50)

                    values_placeholders.append("(%s, %s)")
                    params_list.append(int(ci))
                    params_list.append(final_gaveta)

                    for isbn_k in info["isbns"]:
                        final_gaveta_by_isbn[isbn_k] = final_gaveta
                        if clean_mode == "append" and prior_parts:
                            prior_horus_gavetas_by_isbn[isbn_k] = prior_parts

                params_list.extend([cod_emp, cod_fil, cod_loc])
                cur.execute(
                    f"""
                    UPDATE T
                    SET T.NOM_GAVETA = V.NOM_GAVETA,
                        T.NOM_USU = %s,
                        T.DAT_ULT_ATL = GETDATE()
                    FROM ITENS_LOCAL T
                    INNER JOIN (VALUES {", ".join(values_placeholders)}) AS V(COD_ITEM, NOM_GAVETA)
                        ON T.COD_ITEM = V.COD_ITEM
                    WHERE T.COD_EMPRESA = %s
                      AND T.COD_FILIAL = %s
                      AND T.COD_LOCAL = %s
                    """,
                    tuple(params_list),
                )
                conn.commit()
                updated_count += len(chunk_cis)
                _emit({
                    "stage": "writing_horus",
                    "processed": updated_count + inserted_count,
                    "total": total_to_write,
                    "updated": updated_count,
                    "inserted": inserted_count,
                    "not_found": len(not_found_isbns),
                })

            # 5. INSERT em lotes de 150 (1 round-trip por lote com UPDLOCK curto por lote)
            insert_chunk_size = 150
            for i in range(0, len(to_insert), insert_chunk_size):
                chunk_cis = to_insert[i:i + insert_chunk_size]
                cur.execute(
                    """
                    SELECT ISNULL(MAX(COD_GAVETA), 0) AS MAX_GAV
                    FROM ITENS_LOCAL WITH (UPDLOCK, HOLDLOCK)
                    WHERE COD_EMPRESA = %s AND COD_FILIAL = %s AND COD_LOCAL = %s
                    """,
                    (cod_emp, cod_fil, cod_loc),
                )
                max_row = cur.fetchone()
                next_cod_gaveta = int((max_row or {}).get("MAX_GAV") or 0) + 1

                values_placeholders = []
                params_list = []
                for ci in chunk_cis:
                    info = target_by_cod_item[ci]
                    final_gaveta = format_horus_gaveta_list(info["addresses"], max_len=50)
                    values_placeholders.append("(%s, %s, %s, %s, %s, %s, %s, GETDATE())")
                    params_list.extend([
                        cod_emp,
                        cod_fil,
                        cod_loc,
                        int(ci),
                        next_cod_gaveta,
                        final_gaveta,
                        clean_user,
                    ])
                    next_cod_gaveta += 1
                    for isbn_k in info["isbns"]:
                        final_gaveta_by_isbn[isbn_k] = final_gaveta

                cur.execute(
                    f"""
                    INSERT INTO ITENS_LOCAL
                        (COD_EMPRESA, COD_FILIAL, COD_LOCAL, COD_ITEM, COD_GAVETA, NOM_GAVETA, NOM_USU, DAT_ULT_ATL)
                    VALUES {", ".join(values_placeholders)}
                    """,
                    tuple(params_list),
                )
                conn.commit()
                inserted_count += len(chunk_cis)
                _emit({
                    "stage": "writing_horus",
                    "processed": updated_count + inserted_count,
                    "total": total_to_write,
                    "updated": updated_count,
                    "inserted": inserted_count,
                    "not_found": len(not_found_isbns),
                })

        synced_isbns = list(resolved_cod_by_isbn.keys())
        cod_item_by_isbn = {k: str(v) for k, v in resolved_cod_by_isbn.items()}
        logger.info(
            f"[HorusGavetas] Sync ({clean_mode}) concluído company={company_id} emp={cod_emp} fil={cod_fil} loc={cod_loc}: "
            f"updated={updated_count}, inserted={inserted_count}, not_found={len(not_found_isbns)}"
        )
        return {
            "attempted": True,
            "mode": clean_mode,
            "updated": updated_count,
            "inserted": inserted_count,
            "not_found": len(not_found_isbns),
            "not_found_sample": not_found_isbns[:30],
            "synced_isbns": synced_isbns,
            "cod_item_by_isbn": cod_item_by_isbn,
            "final_gaveta_by_isbn": final_gaveta_by_isbn,
            "prior_horus_gavetas_by_isbn": prior_horus_gavetas_by_isbn,
            "errors": [],
        }
    except HTTPException:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        logger.exception(f"[HorusGavetas] Erro ao atualizar ITENS_LOCAL no Horus (company={company_id}): {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Falha ao atualizar gavetas (ITENS_LOCAL) no Horus Direct: {str(exc)}",
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
