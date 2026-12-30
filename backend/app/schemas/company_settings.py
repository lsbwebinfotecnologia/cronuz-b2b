from pydantic import BaseModel
from typing import Optional, Dict, Any
from datetime import datetime

class CompanySettingsBase(BaseModel):
    business_model: Optional[str] = "B2B_CRONUZ"
    horus_enabled: Optional[bool] = False
    horus_url: Optional[str] = None
    horus_port: Optional[str] = None
    horus_username: Optional[str] = None
    horus_password: Optional[str] = None
    horus_company: Optional[str] = None
    horus_branch: Optional[str] = None
    horus_default_b2b_guid: Optional[str] = None
    horus_api_mode: Optional[str] = "B2B"
    horus_legacy_pagination: Optional[bool] = False
    horus_stock_local: Optional[str] = None
    horus_hide_zero_balance: Optional[bool] = False
    horus_use_stock_location_filter: Optional[bool] = False  # True = envia SD_COD_EMPRESA/FILIAL/LOCAL_ESTOQUE; False = filtro geral via ID_DOC+ID_GUID
    horus_use_cronuz_discount: Optional[bool] = False  # Aplica customer.discount sobre VLR_CAPA (ignora VLR_LIQ_CLI do Horus)
    bookinfo_api_key: Optional[str] = None
    bookinfo_sync_enabled: Optional[bool] = False
    bookinfo_purchase_auto: Optional[bool] = False
    bookinfo_purchase_interval_minutes: Optional[int] = 15
    bookinfo_notify_processing_early: Optional[bool] = False
    bookinfo_analysis_timing: Optional[str] = "BEFORE_CONFERENCE"
    bookinfo_min_stock_buffer: Optional[int] = 0
    bookinfo_block_consign_low_stock: Optional[bool] = False
    bookinfo_consign_low_stock_threshold: Optional[int] = 5
    bookinfo_check_existing_consign_balance: Optional[bool] = False
    bookinfo_max_consign_client_units: Optional[int] = 10
    bookinfo_allow_partial_fulfill: Optional[bool] = True
    bookinfo_allow_edit_origin_order: Optional[bool] = False
    bookinfo_campaigns_enabled: Optional[bool] = False
    metabooks_api_key: Optional[str] = None
    cover_image_base_url: Optional[str] = None
    cover_image_secondary_base_url: Optional[str] = None
    allow_backorder: Optional[bool] = False
    max_backorder_qty: Optional[int] = 0
    pdv_type: Optional[str] = "NON_FISCAL"
    pdv_allow_out_of_stock: Optional[bool] = False
    pdv_max_installments: Optional[int] = 12
    pdv_min_installment_amount: Optional[float] = 5.00
    pdv_supervisor_password: Optional[str] = None
    has_commercial_supervisor_password: Optional[bool] = False
    pdv_desktop_license_enabled: Optional[bool] = False
    pdv_desktop_expires_at: Optional[datetime] = None
    pdv_desktop_license_key: Optional[str] = None
    pdv_horus_range_sync_enabled: Optional[bool] = False
    efi_sandbox: Optional[bool] = True
    efi_client_id: Optional[str] = None
    efi_client_secret: Optional[str] = None
    efi_payee_code: Optional[str] = None
    efi_certificate_path: Optional[str] = None
    
    inter_enabled: Optional[bool] = False
    inter_sandbox: Optional[bool] = True
    inter_api_version: Optional[str] = "V2"
    inter_client_id: Optional[str] = None
    inter_client_secret: Optional[str] = None
    inter_cert_path: Optional[str] = None
    inter_key_path: Optional[str] = None
    inter_cert_content: Optional[str] = None
    inter_key_content: Optional[str] = None
    inter_account_number: Optional[str] = None
    
    payment_gateway_active: Optional[str] = "EFI"
    cielo_client_id: Optional[str] = None
    cielo_client_secret: Optional[str] = None
    cielo_merchant_id: Optional[str] = None
    rede_pv: Optional[str] = None
    rede_token: Optional[str] = None
    vindi_api_key: Optional[str] = None
    
    freight_gateway_active: Optional[str] = None
    origin_zip_code: Optional[str] = None
    correios_user: Optional[str] = None
    correios_password: Optional[str] = None
    frenet_token: Optional[str] = None
    jadlog_token: Optional[str] = None
    tray_envios_token: Optional[str] = None

    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    smtp_bcc_email: Optional[str] = None
    smtp_use_ssl: Optional[bool] = False
    b2b_showcases_config: Optional[Dict[str, Any]] = None
    b2b_show_stock_quantity: Optional[bool] = True

    # Horus SQL Direct
    horus_sql_enabled: Optional[bool] = False
    horus_sql_host: Optional[str] = None
    horus_sql_port: Optional[str] = None
    horus_sql_database: Optional[str] = None
    horus_sql_username: Optional[str] = None
    horus_sql_password: Optional[str] = None  # nunca retornado em plaintext pela API
    horus_sql_cod_empresa: Optional[str] = None
    horus_sql_cod_filial: Optional[str] = None
    horus_sql_feature_vindi_baixa: Optional[bool] = False
    horus_sql_feature_conciliador_padrao: Optional[bool] = False
    horus_sql_feature_pedidos: Optional[bool] = False
    horus_sql_feature_dbm: Optional[bool] = False

    # Horus Banking Parameters (Borderô)
    horus_banco_forma_pagto: Optional[str] = None
    horus_banco_codigo: Optional[str] = None
    horus_banco_agencia: Optional[str] = None
    horus_banco_conta: Optional[str] = None
    horus_banco_carteira: Optional[str] = None

    # Horus Sales Parameters
    horus_vendas_metodo: Optional[str] = None

    # Regras Fiscais de Vendas (CFOPs) & Inteligência de BI
    sales_cfops: Optional[str] = "5101,5102,6101,6102,5114,6114,5115,6115,5403,6403,5405,6405"
    consign_cfops: Optional[str] = "5917,6917"
    dev_sales_cfops: Optional[str] = "1201,1202,2201,2202,1411,2411"
    dev_consign_cfops: Optional[str] = "1918,2918"
    horus_bi_sync_enabled: Optional[bool] = False

    # Storefront Aberto B2C & Integração Tray E-commerce
    b2c_storefront_open: Optional[bool] = False
    b2c_checkout_mode: Optional[str] = "NATIVE_GATEWAY"
    b2c_lgpd_terms_text: Optional[str] = None
    b2c_default_freight_value: Optional[float] = 0.00
    b2c_free_shipping_min_value: Optional[float] = 0.00
    b2c_showcases_config: Optional[Dict[str, Any]] = None

    tray_enabled: Optional[bool] = False
    tray_store_url: Optional[str] = None
    tray_api_address: Optional[str] = None
    tray_store_id: Optional[str] = None
    tray_consumer_key: Optional[str] = None
    tray_consumer_secret: Optional[str] = None
    tray_auth_code: Optional[str] = None
    tray_access_token: Optional[str] = None
    tray_refresh_token: Optional[str] = None
    tray_token_expires_at: Optional[datetime] = None

    horus_bridge_enabled: Optional[bool] = False
    horus_bridge_expires_at: Optional[datetime] = None
    horus_bridge_license_key: Optional[str] = None
    horus_bridge_api_username: Optional[str] = None
    horus_bridge_api_password: Optional[str] = None
    horus_bridge_api_token: Optional[str] = None
    horus_bridge_rate_limit_per_min: Optional[int] = 120
    horus_bridge_allow_financial_sql: Optional[bool] = True
    horus_bridge_custom_gateway_url: Optional[str] = None

    meli_enabled: Optional[bool] = False
    meli_app_id: Optional[str] = None
    meli_client_secret: Optional[str] = None
    meli_redirect_uri: Optional[str] = None
    meli_user_id: Optional[str] = None
    meli_nickname: Optional[str] = None
    meli_access_token: Optional[str] = None
    meli_refresh_token: Optional[str] = None
    meli_token_expires_at: Optional[datetime] = None
    meli_preset_config: Optional[Dict[str, Any]] = None

    stock_alert_threshold: Optional[int] = 0
    horus_sql_feature_analise_itens: Optional[bool] = False
    horus_sql_feature_compras: Optional[bool] = False
    horus_sql_feature_relatorios_dinamicos: Optional[bool] = False
    horus_sql_feature_consignacao_fornecedores: Optional[bool] = False
    horus_sql_feature_financeiro_dia: Optional[bool] = False
    horus_sql_feature_fechamento_eventos: Optional[bool] = False
    horus_sql_feature_precificacao_pdv: Optional[bool] = False
    horus_sql_feature_dashboard_vendas: Optional[bool] = False
    horus_sql_feature_dashboard_consig_fornecedores: Optional[bool] = False
    horus_sql_feature_dashboard_consig_clientes: Optional[bool] = False
    horus_sql_feature_dashboard_consig_exposicao: Optional[bool] = False
    dbm_pdf_catalog_config: Optional[Dict[str, Any]] = None
    acerto_cfops: Optional[str] = "5113,5114,6113,6114"


class CompanySettingsUpdate(CompanySettingsBase):
    pass

class CompanySettingsInDBBase(CompanySettingsBase):
    id: int
    company_id: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class CompanySettings(CompanySettingsInDBBase):
    pass
