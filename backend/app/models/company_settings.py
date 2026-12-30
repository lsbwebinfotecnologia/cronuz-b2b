from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, Boolean, JSON, Numeric
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.session import Base

class CompanySettings(Base):
    __tablename__ = "cmp_settings"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("cmp_company.id"), unique=True, nullable=False)
    # Business Model (Platform Mode)
    business_model = Column(String(50), default='B2B_CRONUZ', nullable=False) # B2B_HORUS, B2B_CRONUZ, CRONUZ_COMMERCE
    
    # Horus ERP Integration
    horus_enabled = Column(Boolean, default=False, nullable=False)
    horus_url = Column(String(255), nullable=True)
    horus_port = Column(String(50), nullable=True)
    horus_username = Column(String(255), nullable=True)
    horus_password = Column(String(255), nullable=True)
    horus_company = Column(String(50), nullable=True)
    horus_branch = Column(String(50), nullable=True)
    horus_default_b2b_guid = Column(String(100), nullable=True) # Fallback GUID for PDV and public searches
    horus_api_mode = Column(String(20), default='B2B', nullable=False) # 'B2B' or 'STANDARD'
    horus_legacy_pagination = Column(Boolean, default=False, nullable=False) # True = omit OFFSET and LIMIT
    horus_stock_local = Column(String(50), nullable=True)
    horus_hide_zero_balance = Column(Boolean, default=False, nullable=False)
    # ── REGRA DE FILTRO DE ESTOQUE ──────────────────────────────────────────────
    # False (padrão): busca geral — envia apenas ID_DOC + ID_GUID ao Horus B2B.
    #                 O Horus retorna o saldo consolidado de todos os locais.
    # True           : busca por local — envia SD_COD_EMPRESA + SD_COD_FILIAL +
    #                  SD_LOCAL_ESTOQUE para restringir ao local configurado em
    #                  horus_stock_local. Use quando a editora tem múltiplos
    #                  depósitos/filiais e não quer exibir estoque de outros locais.
    # ── IMPORTANTE: ao adicionar lógica no Busca_AcervoB2B, respeitar este flag ──
    horus_use_stock_location_filter = Column(Boolean, default=False, nullable=False)
    horus_use_cronuz_discount = Column(Boolean, default=False, nullable=False)  # Se True (B2B_HORUS): ignora VLR_LIQ_CLI do Horus e aplica customer.discount sobre VLR_CAPA
    
    bookinfo_api_key = Column(Text, nullable=True)
    bookinfo_sync_enabled = Column(Boolean, default=False, nullable=False) # Ligar/Desligar integracao automatica
    bookinfo_purchase_auto = Column(Boolean, default=False, nullable=False) # Automacao de pedidos de compra (job scheduler)
    bookinfo_purchase_interval_minutes = Column(Integer, default=15, nullable=False) # Intervalo do job de compras em minutos (default 15)
    bookinfo_purchase_last_run = Column(DateTime(timezone=True), nullable=True)
    bookinfo_notify_processing_early = Column(Boolean, default=False, nullable=False) # True = avisar antes de faturar
    bookinfo_analysis_timing = Column(String(30), default='BEFORE_CONFERENCE', nullable=False) # BEFORE_CONFERENCE or AFTER_CONFERENCE
    bookinfo_min_stock_buffer = Column(Integer, default=0, nullable=False) # Buffer de estoque minimo
    bookinfo_block_consign_low_stock = Column(Boolean, default=False, nullable=False) # Bloqueia consignacao com estoque critico
    bookinfo_consign_low_stock_threshold = Column(Integer, default=5, nullable=False) # Limite de estoque critico para consignacao
    bookinfo_check_existing_consign_balance = Column(Boolean, default=False, nullable=False) # Checa saldo consignado atual com cliente
    bookinfo_max_consign_client_units = Column(Integer, default=10, nullable=False) # Teto maximo de unidades consignadas por cliente
    bookinfo_allow_partial_fulfill = Column(Boolean, default=True, nullable=False) # Permite atendimento parcial nas regras
    bookinfo_allow_edit_origin_order = Column(Boolean, default=False, server_default="false", nullable=False) # Permite alterar pedido origem Bookinfo (adicionar itens via API Horus e aumentar quantidades)
    bookinfo_campaigns_enabled = Column(Boolean, default=False, server_default="false", nullable=False) # Ativa módulo de Campanhas / Planilhas Consolidadas Bookinfo para o seller
    metabooks_api_key = Column(String(255), nullable=True)
    cover_image_base_url = Column(String(500), nullable=True)
    cover_image_secondary_base_url = Column(String(500), nullable=True)
    
    # Advanced Stock Config
    allow_backorder = Column(Boolean, default=False, nullable=False)
    max_backorder_qty = Column(Integer, default=0, nullable=False)
    
    # Point of Sale (PDV) Config
    pdv_type = Column(String(50), default='NON_FISCAL', nullable=False) # 'FISCAL' or 'NON_FISCAL'
    pdv_allow_out_of_stock = Column(Boolean, default=False, nullable=False)
    pdv_max_installments = Column(Integer, default=12, nullable=False)
    pdv_min_installment_amount = Column(Numeric(10, 2), default=5.00, nullable=False)
    pdv_supervisor_password = Column(String(100), nullable=True)
    commercial_supervisor_password_hash = Column(String(255), nullable=True)
    pdv_desktop_license_enabled = Column(Boolean, default=False, nullable=False, server_default="false")
    pdv_desktop_expires_at = Column(DateTime(timezone=True), nullable=True)
    pdv_desktop_license_key = Column(String(500), nullable=True)
    pdv_horus_range_sync_enabled = Column(Boolean, default=False, nullable=False, server_default="false")
    
    # Cafeteria
    cafeteria_menu_token = Column(String(64), unique=True, index=True, nullable=True)
    
    # Efí (Gerencianet) Pagamentos & Assinaturas
    efi_sandbox = Column(Boolean, default=True, nullable=False)
    efi_client_id = Column(String(255), nullable=True)
    efi_client_secret = Column(String(255), nullable=True)
    efi_payee_code = Column(String(255), nullable=True) 
    efi_certificate_path = Column(String(500), nullable=True)

    # Banco Inter Integracao
    inter_enabled = Column(Boolean, default=False, nullable=False)
    inter_sandbox = Column(Boolean, default=True, nullable=False)
    inter_api_version = Column(String(10), default="V2", nullable=False) # 'V2' or 'V3'
    inter_client_id = Column(String(255), nullable=True)
    inter_client_secret = Column(String(255), nullable=True)
    inter_cert_path = Column(String(500), nullable=True)
    inter_key_path = Column(String(500), nullable=True)
    inter_cert_content = Column(String, nullable=True)
    inter_key_content = Column(String, nullable=True)
    inter_account_number = Column(String(50), nullable=True)

    # Gateways de Pagamento (Loja Virtual)
    payment_gateway_active = Column(String(50), default='EFI', nullable=False) # EFI, CIELO, REDE, VINDI
    cielo_client_id = Column(String(255), nullable=True)
    cielo_client_secret = Column(String(255), nullable=True)
    cielo_merchant_id = Column(String(255), nullable=True)
    rede_pv = Column(String(255), nullable=True)
    rede_token = Column(String(255), nullable=True)
    vindi_api_key = Column(String(255), nullable=True)

    # Gateways de Frete (Loja Virtual)
    freight_gateway_active = Column(String(50), nullable=True) # CORREIOS, FRENET, JADLOG, TRAY
    origin_zip_code = Column(String(20), nullable=True)
    correios_user = Column(String(255), nullable=True)
    correios_password = Column(String(255), nullable=True)
    frenet_token = Column(String(255), nullable=True)
    jadlog_token = Column(String(255), nullable=True)
    tray_envios_token = Column(String(255), nullable=True)


    # SMTP Config (Transational Emails)
    smtp_host = Column(String(255), nullable=True)
    smtp_port = Column(Integer, nullable=True)
    smtp_username = Column(String(255), nullable=True)
    smtp_password = Column(String(255), nullable=True)
    smtp_from_email = Column(String(255), nullable=True)
    smtp_use_ssl = Column(Boolean, default=False, nullable=False)
    smtp_bcc_email = Column(String(255), nullable=True)

    # Audit trail
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # B2B Dynamics
    b2b_showcases_config = Column(JSON, nullable=True)
    b2b_show_stock_quantity = Column(Boolean, default=True, nullable=False)

    # ── Horus SQL Direct ────────────────────────────────────────────────────────
    # Conexão direta ao SQL Server do Horus ERP (independente da API REST).
    # horus_sql_password é SEMPRE armazenado criptografado com Fernet.
    # Nunca persiste em plaintext — descriptografar apenas em runtime no job/client.
    horus_sql_enabled     = Column(Boolean, default=False, nullable=False)
    horus_sql_host        = Column(String(255), nullable=True)   # IP ou hostname do SQL Server
    horus_sql_port        = Column(String(10),  nullable=True)   # Porta (padrão: 1433)
    horus_sql_database    = Column(String(100), nullable=True)   # Nome do banco (ex: admlivros)
    horus_sql_username    = Column(String(100), nullable=True)   # Usuário SQL (ex: sa)
    horus_sql_password    = Column(String(500), nullable=True)   # Senha CRIPTOGRAFADA com Fernet
    horus_sql_cod_empresa = Column(String(20),  nullable=True)   # Código empresa no Horus
    horus_sql_cod_filial  = Column(String(20),  nullable=True)   # Código filial no Horus

    # ── Horus SQL — Sub-funcionalidades habilitadas pelo Master ──────────────
    horus_sql_feature_vindi_baixa = Column(Boolean, nullable=False, default=False)  # Baixa financeira com Vindi (Legado / Dedicado)
    horus_sql_feature_conciliador_padrao = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Conciliador Dinâmico & Construtor de Modelos
    horus_sql_feature_pedidos     = Column(Boolean, nullable=False, default=False)  # Pedidos no Horus Direct
    horus_sql_feature_logistics   = Column(Boolean, nullable=False, default=False)  # Integração com WMS de logística
    horus_sql_feature_dbm         = Column(Boolean, nullable=False, default=False)  # Módulo DBM (Painel Operacional & CRM — Exclusivo EO Editora Olhares)
    horus_sql_feature_analise_itens = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Análise de Itens Multi-Filial (Estoque, Custos, Consignado Enviado/Recebido & Reposição)
    horus_sql_feature_compras = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Compras Multi-Filial (PEDIDOS_COMPRA AP/AE, Fornecedores/Editoras/Descontos & Conciliação de Selo)
    horus_compras_only_direct_consig = Column(Boolean, nullable=False, default=False, server_default="false")  # Quando True, sincroniza/exibe apenas pedidos de Compra Direta ('N') e Entrada em Consignação ('S'), ocultando Acertos ('P'/'F')
    horus_analise_locais_config = Column(JSON, nullable=True)  # Mapa {"<branch_id>": [cod_local, ...]} pré-configurado de locais Venda Disponível ('V') para Análise de Itens e Compras
    horus_sql_feature_relatorios_dinamicos = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Relatórios Dinâmicos Multi-Filial + Copiloto IA (Gemini API)
    horus_sql_feature_consignacao_fornecedores = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Acertos de Consignação com Fornecedores (Cálculo SPA Multi-Filial/Local)
    horus_sql_feature_financeiro_dia = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Financeiro do Dia (Contas a Receber × Contas a Pagar em Tela Única)
    horus_sql_feature_fechamento_eventos = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Fechamento de Eventos (Pré-Venda NFC-e/PDV no Horus Direct)
    horus_sql_feature_precificacao_pdv = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Precificação Direta de PDV (Descontos/Acréscimos em NF_SERIEPARAM_DESC/ASC com Backup)
    horus_sql_feature_dashboard_vendas = Column(Boolean, nullable=False, default=False, server_default="false")  # Módulo Dashboard de Vendas Horus Direct (Rankings Multi-Loja, Metas & Margem)
    horus_sql_feature_dashboard_consig_fornecedores = Column(Boolean, nullable=False, default=False, server_default="false")  # Dash Consignação: Fornecedores (Contratos de Compra 'C')
    horus_sql_feature_dashboard_consig_clientes = Column(Boolean, nullable=False, default=False, server_default="false")  # Dash Consignação: Clientes (Contratos de Venda 'V')
    horus_sql_feature_dashboard_consig_exposicao = Column(Boolean, nullable=False, default=False, server_default="false")  # Dash Consignação: Feiras & Eventos (Contratos de Exposição 'E')

    # ── Horus SQL — Parâmetros Bancários para Borderô Financeiro ─────────────
    horus_banco_forma_pagto = Column(String(50), nullable=True)  # Código forma de pagamento (ex: 01, DIN, CAR)
    horus_banco_codigo      = Column(String(20), nullable=True)  # Código do banco no Horus (ex: 001, 237, 341)
    horus_banco_agencia     = Column(String(20), nullable=True)  # Código da agência
    horus_banco_conta       = Column(String(30), nullable=True)  # Número da conta corrente
    horus_banco_carteira    = Column(String(20), nullable=True)  # Número da carteira bancária

    # ── Horus SQL — Parâmetros de Vendas ─────────────────────────────────────
    horus_vendas_metodo     = Column(String(50), nullable=True)  # Método de venda padrão no Horus (COD_METODO)

    # ── Regras Fiscais de Vendas (CFOPs) & Inteligência de BI ───────────────────
    sales_cfops = Column(String(500), default='5101,5102,6101,6102,5114,6114,5115,6115,5403,6403,5405,6405', nullable=True)
    acerto_cfops = Column(String(500), default='5113,5114,6113,6114', nullable=True, server_default="'5113,5114,6113,6114'")
    consign_cfops = Column(String(500), default='5917,6917', nullable=True)
    dev_sales_cfops = Column(String(500), default='1201,1202,2201,2202,1411,2411', nullable=True)
    dev_consign_cfops = Column(String(500), default='1918,2918', nullable=True)
    
    # Habilitação do Job/Rotina de Sincronização de BI do Hórus por Seller
    horus_bi_sync_enabled = Column(Boolean, default=False, nullable=False)

    # ── Storefront Aberto B2C & Integração Tray E-commerce (REST + MCP) ──────
    b2c_storefront_open        = Column(Boolean, default=False, nullable=False, server_default="false")
    b2c_checkout_mode          = Column(String(30), default='NATIVE_GATEWAY', nullable=False, server_default="'NATIVE_GATEWAY'") # NATIVE_GATEWAY or TRAY_REDIRECT
    b2c_lgpd_terms_text        = Column(String, nullable=True)
    b2c_default_freight_value  = Column(Numeric(10, 2), default=0.00, nullable=False, server_default="0")
    b2c_free_shipping_min_value = Column(Numeric(10, 2), default=0.00, nullable=False, server_default="0")
    b2c_showcases_config       = Column(JSON, nullable=True)

    tray_enabled               = Column(Boolean, default=False, nullable=False, server_default="false")
    tray_store_url             = Column(String(255), nullable=True)
    tray_api_address           = Column(String(255), nullable=True)
    tray_store_id              = Column(String(100), nullable=True)
    tray_consumer_key          = Column(String(255), nullable=True)
    tray_consumer_secret       = Column(String(255), nullable=True)
    tray_auth_code             = Column(String(255), nullable=True)
    tray_access_token          = Column(String(500), nullable=True)
    tray_refresh_token         = Column(String(500), nullable=True)
    tray_token_expires_at      = Column(DateTime(timezone=True), nullable=True)

    # ── API Horus Complementar & Agente Bridge Desktop (.EXE) ───────────────
    horus_bridge_enabled              = Column(Boolean, default=False, nullable=False, server_default="false")
    horus_bridge_expires_at           = Column(DateTime(timezone=True), nullable=True)
    horus_bridge_license_key          = Column(String(512), nullable=True)
    horus_bridge_api_username         = Column(String(100), nullable=True)
    horus_bridge_api_password         = Column(String(255), nullable=True)
    horus_bridge_api_token            = Column(String(255), nullable=True, index=True)
    horus_bridge_rate_limit_per_min   = Column(Integer, default=120, nullable=False, server_default="120")
    horus_bridge_allow_financial_sql  = Column(Boolean, default=True, nullable=False, server_default="true")
    horus_bridge_custom_gateway_url   = Column(String(255), nullable=True)

    # ── Módulo Mercado Livre (OAuth2, Pré-configurações, Categorias & Sync) ──
    meli_enabled                      = Column(Boolean, default=False, nullable=False, server_default="false")
    meli_app_id                       = Column(String(100), nullable=True)
    meli_client_secret                = Column(String(255), nullable=True)
    meli_redirect_uri                 = Column(String(500), nullable=True)
    meli_user_id                      = Column(String(100), nullable=True, index=True)
    meli_nickname                     = Column(String(150), nullable=True)
    meli_access_token                 = Column(String(1000), nullable=True)
    meli_refresh_token                = Column(String(1000), nullable=True)
    meli_token_expires_at             = Column(DateTime(timezone=True), nullable=True)
    meli_preset_config                = Column(JSON, nullable=True)

    # ── Módulo Estante Virtual (JWT 24h, Categorias 1..74, Fila & Webhooks) ──
    ev_enabled                        = Column(Boolean, default=False, nullable=False, server_default="false")
    ev_environment                    = Column(String(30), default="PRODUCAO", nullable=False, server_default="'PRODUCAO'")
    ev_seller_id                      = Column(String(100), nullable=True, index=True)  # id_vendedor fixo fornecido pela EV
    ev_email                          = Column(String(255), nullable=True)
    ev_password                       = Column(String(255), nullable=True)
    ev_auth_token                     = Column(String(1500), nullable=True)
    ev_token_expires_at               = Column(DateTime(timezone=True), nullable=True)
    ev_webhook_secret                 = Column(String(255), nullable=True)
    ev_preset_config                  = Column(JSON, nullable=True)

    # ── Alerta Geral de Estoque Baixo (Visualização de Estoque & Orçamento) ──
    stock_alert_threshold             = Column(Integer, default=0, nullable=False, server_default="0")

    # ── Configurações do PDF Catálogo DBM (Rodapé 4 colunas & Cidade) ────────
    dbm_pdf_catalog_config            = Column(JSON, nullable=True)

    # ────────────────────────────────────────────────────────────────────────────

    company = relationship("Company")

    @property
    def has_commercial_supervisor_password(self) -> bool:
        return bool(self.commercial_supervisor_password_hash and str(self.commercial_supervisor_password_hash).strip())

