"""表頭天氣摘要（臺北今日預報）。需登入。"""
from fastapi import APIRouter, Depends

from app.dependencies import get_current_user
from app.models.user import User
from app.services import cwa_weather

router = APIRouter()


@router.get("/taipei-today")
def taipei_today(current_user: User = Depends(get_current_user)):
    try:
        return cwa_weather.taipei_today_summary()
    except Exception as exc:  # 氣象署無法連線時表頭隱藏天氣，不影響頁面
        return {"available": False, "error": str(exc)}
