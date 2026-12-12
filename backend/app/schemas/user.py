from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime
from app.models.user import UserRole

class UserBase(BaseModel):
    name: str
    email: EmailStr
    document: Optional[str] = None
    type: UserRole
    company_id: Optional[int] = None
    tenant_id: Optional[str] = None
    active: bool = True
    initial_page: Optional[str] = None
    allowed_modules: Optional[list] = None
    allowed_branch_ids: Optional[list] = None
    allowed_report_topics: Optional[list] = None
    horus_compras_only_direct_consig: Optional[bool] = False
    sidebar_collapsed: Optional[bool] = False

class UserCreate(UserBase):
    password: str

class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    document: Optional[str] = None
    type: Optional[UserRole] = None
    company_id: Optional[int] = None
    password: Optional[str] = None
    active: Optional[bool] = None
    initial_page: Optional[str] = None
    allowed_modules: Optional[list] = None
    allowed_branch_ids: Optional[list] = None
    allowed_report_topics: Optional[list] = None
    horus_compras_only_direct_consig: Optional[bool] = None
    sidebar_collapsed: Optional[bool] = False

class UserEmailUpdate(BaseModel):
    email: EmailStr

class UserInDBBase(UserBase):
    id: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class User(UserInDBBase):
    pass
