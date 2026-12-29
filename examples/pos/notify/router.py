from fastapi import APIRouter

router = APIRouter()


@router.post("/notifications")
async def send_notification(message: str):
    return {"accepted": bool(message)}
