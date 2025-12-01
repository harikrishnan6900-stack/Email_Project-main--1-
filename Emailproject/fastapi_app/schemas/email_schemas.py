from pydantic import BaseModel, EmailStr

class EmailCreate(BaseModel):
    receiver_email: str
    subject: str
    body: str

class EmailReply(BaseModel):
    email_id: int
    body: str
    
class EmailUpdate(BaseModel):
    is_important: bool | None = None
    is_favorite: bool | None = None    

class EmailForward(BaseModel):
    email_id: int
    forward_email: EmailStr

    model_config = {
        "json_schema_extra": {
            "example": {
                "email_id": 1,
                "forward_email": "user@stackly.com"
            }
        }
    }

class EmailDraft(BaseModel):
    subject: str
    body: str
    receiver_email: str | None = None
