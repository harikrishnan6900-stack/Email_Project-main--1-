from fastapi import APIRouter, Depends, HTTPException, status, File, UploadFile, Form
from django.contrib.auth import get_user_model
from typing import Optional
from django.core.files.base import ContentFile
from django_backend.models import Email, Attachment
from fastapi_app.schemas.email_schemas import EmailCreate, EmailReply, EmailUpdate
from fastapi_app.dependencies.auth import get_current_user  
from fastapi_app.schemas.email_schemas import EmailForward, EmailDraft
from django.utils import timezone



router = APIRouter()
User = get_user_model()


# Helper: Only stackly.com emails allowed
def ensure_stackly_email(email: str):
    if not email.endswith("@stackly.com"):
        raise HTTPException(
            status_code=400,
            detail="Only stackly.com email addresses are allowed"
        )
        
def get_attachments(email_obj):
    return [
        {"filename": a.file.name, "url": a.file.url} 
        for a in email_obj.attachments.all()
    ]        


# SEND A EMAIL
@router.post("/compose")
def send_email(
    receiver_email: str = Form(...),
    subject: str = Form(...),
    body: str = Form(...),
    
    file: Optional[UploadFile] = File(None),
    
    current_user: User = Depends(get_current_user)
):
    ensure_stackly_email(current_user.email)
    ensure_stackly_email(receiver_email)

    try:
        receiver = User.objects.get(email=receiver_email)
    except User.DoesNotExist:
        raise HTTPException(status_code=404, detail="Receiver does not exist")

    email_obj = Email.objects.create(
        sender=current_user,
        receiver=receiver,
        subject=subject,
        body=body
    )

    file_url = None
    if file:
        file_content = file.file.read()
        attachment = Attachment(email=email_obj)
        attachment.file.save(file.filename, ContentFile(file_content))
        attachment.save()
        file_url = attachment.file.url

    return {
        "message": "Email sent successfully", 
        "id": email_obj.id,
        "attachment": file_url
    }

# REPLY TO A EMAIL
@router.post("/reply")
def reply_email(
    data: EmailReply,
    current_user: User = Depends(get_current_user)
):
    ensure_stackly_email(current_user.email)

    try:
        parent = Email.objects.get(id=data.email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Reply goes back to original sender
    reply = Email.objects.create(
        sender=current_user,
        receiver=parent.sender,
        subject=f"Re: {parent.subject}",
        body=data.body,
        parent=parent
    )

    return {"message": "Reply sent", "id": reply.id}


# INBOX
@router.get("/inbox")
def inbox(current_user: User = Depends(get_current_user)):
    msgs = Email.objects.filter(
        receiver=current_user, 
        is_deleted_by_receiver=False 
    ).order_by("-created_at")

    return [
        {
            "id": m.id,
            "from": m.sender.email,
            "subject": m.subject,
            "body": m.body,
            "date": m.created_at,
            "is_important": m.is_important,
            "is_favorite": m.is_favorite,
            "attachments": get_attachments(m)
        }
        for m in msgs
    ]


# SENT EMAILS
@router.get("/sent")
def sent(current_user: User = Depends(get_current_user)):
    msgs = Email.objects.filter(
        sender=current_user, 
        is_deleted_by_sender=False
    ).order_by("-created_at")

    return [
        {
            "id": m.id,
            "to": m.receiver.email,
            "subject": m.subject,
            "body": m.body,
            "date": m.created_at,
        }
        for m in msgs
    ]


# FULL THREAD VIEW
@router.get("/thread/mail")
def email_thread(
    email_id: int,
    current_user: User = Depends(get_current_user)
):
    try:
        root = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    thread = [root] + list(root.replies.all())

    return [
        {
            "id": m.id,
            "sender": m.sender.email,
            "receiver": m.receiver.email,
            "subject": m.subject,
            "body": m.body,
            "date": m.created_at,
            "attachments": get_attachments(m)
        }
        for m in thread
    ]
    
   # DELETE EMAIL (Soft Delete) 
@router.delete("/Delete", status_code=204)
def delete_email(email_id: int, current_user: User = Depends(get_current_user)):
    try:
        email_obj = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Logic: Mark as deleted based on who the user is
    if current_user == email_obj.sender:
        email_obj.is_deleted_by_sender = True
    elif current_user == email_obj.receiver:
        email_obj.is_deleted_by_receiver = True
    else:
        raise HTTPException(status_code=403, detail="Not authorized to delete this email")

    email_obj.save()
    return None    

# UPDATE FLAGS (Important/Favorite)
@router.patch("/important")
def update_email_important(
    email_id: int,
    is_important: bool,
    current_user: User = Depends(get_current_user)
):
    try:
        email_obj = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Only receiver can mark important
    if current_user != email_obj.receiver:
        raise HTTPException(status_code=403, detail="You can only update flags in your inbox")

    email_obj.is_important = is_important
    email_obj.save()

    return {
        "message": "Important flag updated",
        "is_important": email_obj.is_important
    }

@router.patch("/starred")
def update_email_favorite(
    email_id: int,
    is_favorite: bool,
    current_user: User = Depends(get_current_user)
):
    try:
        email_obj = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Only receiver can mark favorite
    if current_user != email_obj.receiver:
        raise HTTPException(status_code=403, detail="You can only update flags in your inbox")

    email_obj.is_favorite = is_favorite
    email_obj.save()

    return {
        "message": "Favorite flag updated",
        "is_favorite": email_obj.is_favorite
    }



@router.post("/forward")
def forward_email(
    data: EmailForward,
    current_user: User = Depends(get_current_user)
):
    # Validate domains
    ensure_stackly_email(current_user.email)
    ensure_stackly_email(data.forward_email)

    # Get the original email
    try:
        original = Email.objects.get(id=data.email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Validate new receiver
    try:
        new_receiver = User.objects.get(email=data.forward_email)
    except User.DoesNotExist:
        raise HTTPException(status_code=404, detail="Receiver does not exist")

    # Create forwarded email
    forwarded = Email.objects.create(
        sender=current_user,
        receiver=new_receiver,
        subject=f"Fwd: {original.subject}",
        body=(
            f"{original.body}\n\n"
            f"--- Forwarded message ---\n"
            f"From: {original.sender.email}\n"
            f"Date: {original.created_at}\n"
            f"Subject: {original.subject}\n"
        ),
        parent=original
    )

    # Forward attachments also
    for attach in original.attachments.all():
        Attachment.objects.create(
            email=forwarded,
            file=attach.file
        )

@router.get("/drafts")
def get_drafts(current_user: User = Depends(get_current_user)):
    drafts = Email.objects.filter(
        sender=current_user,
        is_draft=True,
        is_deleted_by_sender=False
    ).order_by("-created_at")

    return [
        {
            "id": d.id,
            "subject": d.subject or "(no subject)",
            "to": d.receiver.email if d.receiver else None,
            "body_preview": d.body[:80] + ("..." if len(d.body) > 80 else ""),
            "attachments": get_attachments(d),
            "date": d.created_at,
            "status": "draft"
        }
        for d in drafts
    ]

@router.patch("/move to trash")
def move_to_trash(email_id: int, current_user: User = Depends(get_current_user)):
    try:
        email_obj = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    # Only sender or receiver can trash the email
    if current_user not in [email_obj.sender, email_obj.receiver]:
        raise HTTPException(status_code=403, detail="You cannot delete this email")

    email_obj.is_deleted = True
    email_obj.deleted_at = timezone.now()
    email_obj.save()

    return {"message": "Email moved to trash"}

@router.get("/trash list")
def trash_list(current_user: User = Depends(get_current_user)):
    emails = Email.objects.filter(
        is_deleted=True
    ).filter(
        sender=current_user
    ) | Email.objects.filter(
        is_deleted=True,
        receiver=current_user
    )

    # Auto-delete 30-day expired mails
    for e in emails:
        e.auto_delete_expired()

    emails = emails.filter(is_deleted=True)  # refresh after auto delete

    return [
        {
            "id": e.id,
            "from": e.sender.email,
            "to": e.receiver.email,
            "subject": e.subject,
            "body": e.body,
            "trashed_on": e.deleted_at,
        }
        for e in emails
    ]

@router.patch("/restore trash")
def restore_email(email_id: int, current_user: User = Depends(get_current_user)):
    try:
        email_obj = Email.objects.get(id=email_id)
    except Email.DoesNotExist:
        raise HTTPException(status_code=404, detail="Email not found")

    if current_user not in [email_obj.sender, email_obj.receiver]:
        raise HTTPException(status_code=403, detail="Not allowed")

    if not email_obj.is_deleted:
        return {"message": "Email is not in trash"}

    email_obj.is_deleted = False
    email_obj.deleted_at = None
    email_obj.save()

    return {"message": "Email restored successfully"}
