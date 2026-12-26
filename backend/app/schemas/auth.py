from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    role: Literal["recruiter", "job_seeker"]
    display_name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GuestLoginRequest(BaseModel):
    role: Literal["recruiter", "job_seeker"]


class UpgradeGuestRequest(BaseModel):
    # No role - an upgraded guest keeps the role it was created with, since
    # everything it already made (resume vs. shortlists) belongs to that role.
    email: EmailStr
    password: str = Field(min_length=8)
    display_name: str | None = None


class UserResponse(BaseModel):
    id: int
    email: str
    role: Literal["recruiter", "job_seeker"]
    display_name: str | None = None
    is_guest: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
