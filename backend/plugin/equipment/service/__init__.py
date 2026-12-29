"""Equipment plugin business services."""

from backend.plugin.equipment.service.iot_service import iot_device_service
from backend.plugin.equipment.service.mold_service import mold_service

__all__ = ['iot_device_service', 'mold_service']
