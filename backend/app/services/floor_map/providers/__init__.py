"""
樓層巡檢圖 Provider 註冊表（DEV_SPEC §5）

新模組：新增 providers/{module}.py（繼承 FloorMapProvider），在下方 PROVIDERS 加一行。
"""
from __future__ import annotations

from app.services.floor_map.providers.base import FloorMapProvider
from app.services.floor_map.providers.full_building_inspection import FullBuildingInspectionProvider
from app.services.floor_map.providers.hotel_daily_inspection import HotelDailyInspectionProvider
from app.services.floor_map.providers.hotel_periodic_maintenance import HotelPeriodicMaintenanceProvider
from app.services.floor_map.providers.mall_facility_inspection import MallFacilityInspectionProvider
from app.services.floor_map.providers.mall_full_building_maintenance import MallFullBuildingMaintenanceProvider
from app.services.floor_map.providers.mall_periodic_maintenance import MallPeriodicMaintenanceProvider
from app.services.floor_map.providers.periodic_inspection import (
    FullBuildingPeriodicInspectionProvider, MallPeriodicInspectionProvider,
)

PROVIDERS: dict[str, FloorMapProvider] = {
    p.module: p
    for p in (
        MallFacilityInspectionProvider(),
        FullBuildingInspectionProvider(),
        # 2026-11-04 例行維護類（不列入戰情 KPI，見 periodic_maintenance_common.py）
        MallPeriodicMaintenanceProvider(),
        MallFullBuildingMaintenanceProvider(),
        # 2026-11-10 飯店每日巡檢（新 Ragic 表 17、28～33）
        HotelDailyInspectionProvider(),
        # 2026-11-18 飯店例行維護（Excel 樓層待填，不自動放點）
        HotelPeriodicMaintenanceProvider(),
        # 2026-12-25 商場／全棟週期巡檢（不列入戰情 KPI）
        MallPeriodicInspectionProvider(),
        FullBuildingPeriodicInspectionProvider(),
    )
}


def get_provider(module: str) -> FloorMapProvider | None:
    return PROVIDERS.get(module)
