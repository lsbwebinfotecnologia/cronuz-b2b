import httpx
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models.company_settings import CompanySettings

class HorusConfigurationError(Exception):
    """Raised when Horus ERP is not properly configured or disabled for the company."""
    pass

class HorusClient:
    def __init__(self, db: Session, company_id: int):
        self.db = db
        self.company_id = company_id
        self._settings = self._load_settings()
        self._client = self._build_client()

    def _load_settings(self) -> CompanySettings:
        settings = self.db.query(CompanySettings).filter(CompanySettings.company_id == self.company_id).first()
        if not settings:
            raise HorusConfigurationError(f"No settings found for company ID {self.company_id}.")
        bridge_active = bool(getattr(settings, "horus_bridge_enabled", False))
        if not settings.horus_enabled and not bridge_active:
            raise HorusConfigurationError(f"Horus API is disabled for company ID {self.company_id}.")
        if not bridge_active and not all([settings.horus_url, settings.horus_username, settings.horus_password]):
            raise HorusConfigurationError(f"Horus API configuration is incomplete for company ID {self.company_id}.")
        return settings

    def _should_prefer_bridge(self) -> bool:
        if not getattr(self._settings, "horus_bridge_enabled", False):
            return False
        try:
            from app.api.horus_api_bridge import _get_agent_session
            st = _get_agent_session(self.company_id)
            if not st.is_online():
                return False
            raw_url = (self._settings.horus_url or "").strip().lower()
            if not raw_url or "localhost" in raw_url or "127.0.0.1" in raw_url or "bridge" in raw_url or "open-server" in raw_url:
                return True
            return False
        except Exception:
            return False

    def _can_fallback_to_bridge(self) -> bool:
        if not getattr(self._settings, "horus_bridge_enabled", False):
            return False
        try:
            from app.api.horus_api_bridge import _get_agent_session
            return _get_agent_session(self.company_id).is_online()
        except Exception:
            return False

    def _build_client(self) -> httpx.AsyncClient:
        base_url = (self._settings.horus_url or "http://localhost:8060").strip()
        
        # Robustly inject port into the URL if provided
        if self._settings.horus_port:
            from urllib.parse import urlparse, urlunparse
            parsed = urlparse(base_url)
            # if no scheme, assume http://
            if not parsed.scheme:
                parsed = urlparse(f"http://{base_url}")
                
            netloc = parsed.hostname
            # Only append port if port isn't already in the string
            if parsed.port != int(self._settings.horus_port):
                netloc = f"{netloc}:{self._settings.horus_port}"
                
            base_url = urlunparse((
                parsed.scheme,
                netloc,
                parsed.path if parsed.path else "/",
                parsed.params,
                parsed.query,
                parsed.fragment
            ))
            
        if not base_url.endswith("/"):
             base_url += "/"
             
        if "/Horus/api/TServerB2B" not in base_url:
             base_url += "Horus/api/TServerB2B/"
             
        import base64
        auth_str = f"{self._settings.horus_username or ''}:{self._settings.horus_password or ''}"
        b64_auth = base64.b64encode(auth_str.encode("utf-8")).decode("ascii")
        
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Authorization": f"Basic {b64_auth}"
        }
        
        return httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            # Horus ERP pode ser lento — timeout generoso para não perder requisições
            timeout=httpx.Timeout(
                connect=10.0,   # conexão TCP
                read=90.0,      # aguarda resposta do Horus
                write=15.0,
                pool=5.0,
            ),
            follow_redirects=True
        )

    
    async def get(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Any:
        import logging
        log = logging.getLogger(__name__)
        if self._should_prefer_bridge():
            from app.api.horus_api_bridge import dispatch_command_to_agent
            status_code, data = await dispatch_command_to_agent(
                company_id=self.company_id,
                target_type="HORUS_HTTP",
                method="GET",
                endpoint=endpoint,
                params=params or {},
            )
            log.info(f"[HorusClient.get via Bridge.exe] {endpoint} | HTTP {status_code}")
            return data

        try:
            response = await self._client.get(endpoint, params=params)
            full_url = str(response.url)
            log.info(f"[HorusClient.get] {endpoint} → {full_url} | HTTP {response.status_code}")
            response.raise_for_status()
            text = response.text.strip()
            if text.startswith("\ufeff"):
                text = text[1:]
            import json
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return [{"Falha": True, "Mensagem": f"Resposta inválida da API: {text[:200]}"}]

        except httpx.HTTPStatusError as e:
            full_url = str(e.request.url)
            err_msg = e.response.text
            try:
                json_err = e.response.json()
                if isinstance(json_err, dict) and json_err.get("Mensagem"):
                    err_msg = json_err.get("Mensagem")
                elif isinstance(json_err, list) and len(json_err) > 0 and json_err[0].get("Mensagem"):
                    err_msg = json_err[0].get("Mensagem")
            except Exception:
                pass
            log.error(f"[HorusClient.get] HTTP {e.response.status_code} em {full_url}: {err_msg}")
            raise Exception(f"Hórus HTTP {e.response.status_code} em [{full_url}]: {err_msg}")

        except httpx.RequestError as e:
            if self._can_fallback_to_bridge():
                from app.api.horus_api_bridge import dispatch_command_to_agent
                log.info(f"[HorusClient.get] Fallback automático para HorusAPIBridge.exe em {endpoint}")
                _, data = await dispatch_command_to_agent(
                    company_id=self.company_id,
                    target_type="HORUS_HTTP",
                    method="GET",
                    endpoint=endpoint,
                    params=params or {},
                )
                return data
            # Falha de conexão TCP/DNS/Timeout — endpoint pode não ter respondido
            req_url = str(e.request.url) if e.request else f"{self._client.base_url}{endpoint}"
            err_detail = str(e).strip() or f"{type(e).__name__} (tempo limite ou falha de rede)"
            log.error(f"[HorusClient.get] Falha de conexão em {req_url}: {err_detail}")
            raise Exception(f"Hórus sem conexão [{req_url}]: {err_detail}")

    async def post(self, endpoint: str, json_data: Any, params: Optional[Dict[str, Any]] = None) -> Any:
        import logging
        log = logging.getLogger(__name__)
        if self._should_prefer_bridge():
            from app.api.horus_api_bridge import dispatch_command_to_agent
            status_code, data = await dispatch_command_to_agent(
                company_id=self.company_id,
                target_type="HORUS_HTTP",
                method="POST",
                endpoint=endpoint,
                params=params or {},
                body=json_data,
            )
            log.info(f"[HorusClient.post via Bridge.exe] {endpoint} | HTTP {status_code}")
            return data

        try:
            response = await self._client.post(endpoint, json=json_data, params=params)
            full_url = str(response.url)
            log.info(f"[HorusClient.post] {endpoint} → {full_url} | HTTP {response.status_code}")
            response.raise_for_status()
            text = response.text.strip()
            if text.startswith("\ufeff"):
                text = text[1:]
            import json
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return [{"Falha": True, "Mensagem": f"Resposta inválida da API: {text[:200]}"}]

        except httpx.HTTPStatusError as e:
            full_url = str(e.request.url)
            err_msg = e.response.text
            try:
                json_err = e.response.json()
                if isinstance(json_err, dict) and json_err.get("Mensagem"):
                    err_msg = json_err.get("Mensagem")
                elif isinstance(json_err, list) and len(json_err) > 0 and json_err[0].get("Mensagem"):
                    err_msg = json_err[0].get("Mensagem")
            except Exception:
                pass
            log.error(f"[HorusClient.post] HTTP {e.response.status_code} em {full_url}: {err_msg}")
            raise Exception(f"Hórus HTTP {e.response.status_code} em [{full_url}]: {err_msg}")

        except httpx.RequestError as e:
            if self._can_fallback_to_bridge():
                from app.api.horus_api_bridge import dispatch_command_to_agent
                log.info(f"[HorusClient.post] Fallback automático para HorusAPIBridge.exe em {endpoint}")
                _, data = await dispatch_command_to_agent(
                    company_id=self.company_id,
                    target_type="HORUS_HTTP",
                    method="POST",
                    endpoint=endpoint,
                    params=params or {},
                    body=json_data,
                )
                return data
            req_url = str(e.request.url) if e.request else f"{self._client.base_url}{endpoint}"
            err_detail = str(e).strip() or f"{type(e).__name__} (tempo limite ou falha de rede)"
            log.error(f"[HorusClient.post] Falha de conexão em {req_url}: {err_detail}")
            raise Exception(f"Hórus sem conexão [{req_url}]: {err_detail}")

            
    async def test_api(self) -> Dict[str, Any]:
        """
        Tests if the Horus API is active and responding correctly using the 'Teste1' endpoint.
        Returns a dict with status and message.
        """
        if self._should_prefer_bridge() or self._can_fallback_to_bridge():
            try:
                data = await self.get("Teste1")
                if isinstance(data, list) and len(data) > 0 and data[0].get("ATIVA") == "S":
                    return {
                        "status": "connected",
                        "message": "Integração Horus operando via Agente Local (HorusAPIBridge.exe)."
                    }
            except Exception:
                pass
        try:
            # Utilizing a lightweight endpoint to test connectivity
            response = await self._client.get("Teste1")
            response.raise_for_status()
            
            data = response.json()
            if isinstance(data, list) and len(data) > 0:
                first_item = data[0]
                if first_item.get("Falha"):
                     return {
                        "status": "error",
                        "message": f"API respondeu com falha: {first_item.get('Mensagem')}"
                     }
                elif first_item.get("ATIVA") == "S":
                     return {
                        "status": "connected",
                        "message": "Integração Horus operando normalmente."
                     }
                  
            if isinstance(data, dict):
                if data.get("Falha"):
                     return {
                         "status": "error",
                         "message": f"API respondeu com falha: {data.get('Mensagem')}"
                     }
                elif data.get("ATIVA") == "S":
                     return {
                        "status": "connected",
                        "message": "Integração Horus operando normalmente."
                     }

            return {
                "status": "connected",
                "message": "Conectado. Resposta recebida da API."
            }
        except httpx.HTTPStatusError as e:
            return {
                "status": "error",
                "message": f"Erro de Autorização ou Configuração na API Horus (HTTP {e.response.status_code})."
            }
        except httpx.RequestError as e:
            return {
                "status": "error",
                "message": f"Falha de conexão física com o link da API Horus: {str(e)}"
            }
        except Exception as e:
            return {
                "status": "error",
                "message": f"Erro inesperado ao testar API Horus: {str(e)}"
            }
            
    async def close(self):
        await self._client.aclose()
