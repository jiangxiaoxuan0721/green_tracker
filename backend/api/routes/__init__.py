"""
FastAPI route modules
"""

from .auth import router as auth_router
from .collection_session import router as collection_session_router
from .device import router as device_router
from .feedback import router as feedback_router
from .field import router as field_router
from .admin_database import router as admin_database_router
from .admin_platform import router as admin_platform_router
from .raw_data import router as raw_data_router
from .api_key import router as api_key_router
from .algorithm import router as algorithm_router
from .algorithm_edge import router as algorithm_edge_router
from .log import router as log_router
from .device_command import router as device_command_router
from .annotation import router as annotation_router

__all__ = [
    "auth_router",
    "collection_session_router",
    "device_router",
    "feedback_router",
    "field_router",
    "raw_data_router",
    "api_key_router",
    "admin_database_router",
    "admin_platform_router",
    "algorithm_router",
    "algorithm_edge_router",
    "log_router",
    "device_command_router",
    "annotation_router",
]