"""
Helpers centralizados de escopo de acesso por usuário Seller:
  - allowed_branch_ids: lista de IDs de `cmp_seller_branch` liberados para o login (None/vazio = todas as filiais)
  - allowed_report_topics: lista de `dataset_id` de Relatórios Dinâmicos liberados (None/vazio = todos os assuntos)

Regras de segurança:
  - Usuários MASTER sempre possuem acesso total (retorna None = sem restrição).
  - Usuários SELLER com campo nulo ou vazio possuem acesso total (retrocompatibilidade 100%).
  - Usuários SELLER com lista preenchida têm acesso estritamente limitado aos itens liberados,
    tanto na listagem quanto na execução/exportação/validação no backend.
"""
from typing import Any, Iterable, List, Optional, Sequence, TypeVar
from fastapi import HTTPException

T = TypeVar("T")


def _is_master_user(current_user: Any) -> bool:
    if current_user is None:
        return False
    if isinstance(current_user, dict):
        utype = str(current_user.get("type") or "").upper()
    else:
        raw_type = getattr(current_user, "type", "")
        utype = str(raw_type.value if hasattr(raw_type, "value") else raw_type).upper()
    return utype == "MASTER"


def get_user_allowed_branch_ids(current_user: Any) -> Optional[List[int]]:
    """
    Retorna None se o usuário pode acessar TODAS as filiais da empresa,
    ou uma lista de inteiros positivos com os IDs de `cmp_seller_branch` liberados.
    """
    if current_user is None or _is_master_user(current_user):
        return None
    raw = (
        current_user.get("allowed_branch_ids")
        if isinstance(current_user, dict)
        else getattr(current_user, "allowed_branch_ids", None)
    )
    if not isinstance(raw, list) or len(raw) == 0:
        return None
    cleaned: List[int] = []
    for item in raw:
        try:
            val = int(item)
            if val > 0 and val not in cleaned:
                cleaned.append(val)
        except Exception:
            continue
    return cleaned if cleaned else None


def get_user_allowed_report_topics(current_user: Any) -> Optional[List[str]]:
    """
    Retorna None se o usuário pode acessar TODOS os assuntos de relatórios dinâmicos,
    ou uma lista de `dataset_id` (strings) permitidos.
    """
    if current_user is None or _is_master_user(current_user):
        return None
    raw = (
        current_user.get("allowed_report_topics")
        if isinstance(current_user, dict)
        else getattr(current_user, "allowed_report_topics", None)
    )
    if not isinstance(raw, list) or len(raw) == 0:
        return None
    cleaned: List[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s and s not in cleaned:
            cleaned.append(s)
    return cleaned if cleaned else None


def filter_branches_for_user(branches: Sequence[T], current_user: Any) -> List[T]:
    """
    Filtra uma lista de `SellerBranch` (ORM) ou `dict` (contendo chave 'id')
    mantendo apenas as filiais liberadas para o usuário.
    """
    allowed = get_user_allowed_branch_ids(current_user)
    if allowed is None:
        return list(branches)
    allowed_set = set(allowed)
    result: List[T] = []
    for b in branches:
        bid = b.get("id") if isinstance(b, dict) else getattr(b, "id", None)
        try:
            if bid is not None and int(bid) in allowed_set:
                result.append(b)
        except Exception:
            continue
    return result


def assert_branch_allowed(branch_id: Optional[int], current_user: Any) -> None:
    """
    Garante que o usuário tem permissão para acessar a filial informada.
    Lança HTTP 403 se o login tiver restrição de filiais e `branch_id` estiver fora da lista.
    """
    if branch_id is None:
        return
    allowed = get_user_allowed_branch_ids(current_user)
    if allowed is None:
        return
    try:
        bid = int(branch_id)
    except Exception:
        raise HTTPException(status_code=403, detail="Filial não autorizada para este usuário.")
    if bid not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Seu usuário não possui permissão para acessar dados desta filial.",
        )


def resolve_target_branches_for_user(
    allowed_branches: Sequence[dict],
    requested_branch_ids: Optional[Iterable[int]],
    current_user: Any,
) -> List[dict]:
    """
    Resolve as filiais efetivas a consultar em módulos multi-filial.
    - `allowed_branches` já deve estar filtrado via `filter_branches_for_user`.
    - Se `requested_branch_ids` contiver algum ID fora de `allowed_branches` para um usuário restrito,
      lança HTTP 403 imediatamente (evita bypass via API).
    - Se `requested_branch_ids` for vazio/None, retorna todas as `allowed_branches` do usuário.
    """
    allowed_scope = get_user_allowed_branch_ids(current_user)
    req_list: List[int] = []
    if requested_branch_ids:
        for r in requested_branch_ids:
            try:
                req_list.append(int(r))
            except Exception:
                continue

    if allowed_scope is not None:
        allowed_set = set(allowed_scope)
        for rid in req_list:
            if rid not in allowed_set:
                raise HTTPException(
                    status_code=403,
                    detail="Seu usuário não possui permissão para consultar uma ou mais filiais selecionadas.",
                )

    if req_list:
        return [b for b in allowed_branches if int(b["id"]) in req_list]
    return list(allowed_branches)


def assert_report_topic_allowed(dataset_id: str, current_user: Any) -> None:
    """
    Garante que o usuário tem permissão para consultar o assunto (`dataset_id`)
    no módulo Relatórios Dinâmicos Horus Direct.
    """
    allowed = get_user_allowed_report_topics(current_user)
    if allowed is None:
        return
    if str(dataset_id or "").strip() not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Seu usuário não possui permissão para consultar relatórios deste assunto.",
        )
