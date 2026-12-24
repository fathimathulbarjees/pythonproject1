from pydantic import BaseModel, EmailStr,Field
from pydantic_extra_types.coordinate import Latitude, Longitude
from typing import Optional, Any
from datetime import time



class User(BaseModel):
    username: str
    email: EmailStr
    password: str


# class RegisterUser(BaseModel):
#     username: str
#     email: EmailStr
#     password: str
#     roles: list[str]



class RegisterUser(BaseModel):
    username: Optional[str] = None
    profile_photo: Optional[str] = None
    email: Optional[EmailStr] = None
    gender: Optional[str] = None
    phone_number: Optional[str] = None
    password: Optional[str] = None
    place: Optional[str] = None
    address: Optional[str] = None
    role: Optional[str] = None


class RegistrationFieldUpdate(BaseModel):
    field: str
    value: Any
    
    
# class PersonalDetails(BaseModel):
#     date_of_birth: str
#     gender: str
#     profile_photo: str    


class LoginUser(BaseModel):
    username: str
    password: str


class Role(BaseModel):
    role_name: str


class UserRole(BaseModel):
    user_id: str
    role_id: str


class Permission(BaseModel):
    permission_name: str


class RolePermission(BaseModel):
    role_id: str
    permission_id: str
    
    
    
class Venue(BaseModel):
    venue_name: str = Field(min_length=1)
    location: str = Field(min_length=1)
    description: str = Field(min_length=1)

    court_count: int = Field(gt=0)

    opening_time: time
    closing_time: time

    hourly_price: float = Field(gt=0)

    latitude: Latitude
    longitude: Longitude