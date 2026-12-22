from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime

class ProductAddressBase(BaseModel):
    branch_id: int
    cod_local_estoque: Optional[str] = None
    isbn: str
    horus_cod_item: Optional[str] = None
    title: Optional[str] = None
    address: str
    quantity: int = 0
    is_default: bool = False
    notes: Optional[str] = None

class ProductAddressCreate(ProductAddressBase):
    sync_horus: bool = False
    horus_mode: str = "replace"  # "replace" ou "append"

class ProductAddressUpdate(BaseModel):
    branch_id: Optional[int] = None
    cod_local_estoque: Optional[str] = None
    isbn: Optional[str] = None
    horus_cod_item: Optional[str] = None
    title: Optional[str] = None
    address: Optional[str] = None
    quantity: Optional[int] = None
    is_default: Optional[bool] = None
    notes: Optional[str] = None
    sync_horus: bool = False
    horus_mode: str = "replace"  # "replace" ou "append"

class ProductAddressResponse(ProductAddressBase):
    id: int
    company_id: int
    horus_synced_at: Optional[datetime] = None
    created_by_user_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    branch_name: Optional[str] = None
    creator_name: Optional[str] = None
    total_isbn_quantity: Optional[int] = None
    isbn_address_count: Optional[int] = None

    class Config:
        from_attributes = True

class ProductAddressSyncItem(BaseModel):
    branch_id: int
    cod_local_estoque: Optional[str] = None
    isbn: str
    horus_cod_item: Optional[str] = None
    title: Optional[str] = None
    address: str
    quantity: Optional[int] = 1
    is_default: Optional[bool] = False
    notes: Optional[str] = None
    scanned_at: Optional[datetime] = None

class ProductAddressSyncBatchRequest(BaseModel):
    items: List[ProductAddressSyncItem]
    mode: Optional[str] = "append"  # "append" (default) or "replace"
    sync_horus: bool = False
    horus_mode: str = "replace"  # "replace" ou "append"

class HorusSyncResult(BaseModel):
    attempted: bool = False
    mode: str = "replace"
    updated: int = 0
    inserted: int = 0
    not_found: int = 0
    cronuz_synced_from_horus: int = 0
    not_found_sample: List[str] = []
    errors: List[str] = []

class ProductAddressSyncBatchResponse(BaseModel):
    inserted_count: int
    updated_count: int
    total_received: int
    errors: List[str] = []
    horus_sync: Optional[HorusSyncResult] = None

class ProductAddressUploadSummary(BaseModel):
    total_rows: int
    inserted: int
    updated: int
    skipped: int
    errors: List[str] = []
    horus_sync: Optional[HorusSyncResult] = None

class ProductAddressHorusSyncRequest(BaseModel):
    branch_id: int
    cod_local_estoque: str
    only_unsynced: bool = False
    horus_mode: str = "replace"  # "replace" ou "append"

class ProductAddressHorusImportRequest(BaseModel):
    branch_id: int
    cod_local_estoque: str
    overwrite_existing: bool = False

class ProductAddressSetDefaultRequest(BaseModel):
    sync_horus: bool = True
    horus_mode: str = "replace"  # "replace" ou "append"
