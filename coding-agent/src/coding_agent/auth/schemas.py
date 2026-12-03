from pydantic import BaseModel


class EmailInput(BaseModel):
    email: str

class OTPInput(BaseModel):
    request_id: str
    otp: str

class PasswordInput(BaseModel):
    password: str
    confirm_password: str

class LoginInput(BaseModel):
    email: str
    password: str
