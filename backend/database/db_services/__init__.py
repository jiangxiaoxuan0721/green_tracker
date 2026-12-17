"""
数据库服务模块
提供对数据库模型的业务操作封装
"""

from .user_service import (
    create_user,
    verify_user,
    get_user_by_id,
    get_user_by_username,
    get_user_by_email,
    update_user_email,
    reset_password,
    save_verification_code,
    verify_and_clear_code,
    cleanup_pending_user,
    is_admin,
    ensure_admin_user,
)

from .feedback_service import (
    create_feedback,
    get_feedback_by_id,
    get_all_feedback
)

from .field_service import (
    create_field,
    get_field_by_id,
    update_field,
    delete_field,
)

from .device_service import (
    create_device,
    get_device_by_id,
    update_device,
    delete_device,
    restore_device
)

from .collection_session_service import (
    create_collection_session,
    get_collection_session_by_id,
    get_collection_sessions_by_field,
    update_collection_session,
    delete_collection_session,
    get_latest_collection_session_by_field,
    get_collection_sessions_by_status,
    get_collection_sessions_with_field_info,
    count_collection_sessions_with_field_info,
    get_available_sessions_for_device,
    auto_complete_expired_sessions
)

from .raw_data_service import (
    create_raw_data,
    get_raw_data_by_id,
    get_raw_data_list_for_frontend,
    update_processing_status,
    update_ai_status,
    add_raw_data_tag,
    get_raw_data_tags
)

from .algorithm_service import (
    create_algorithm,
    get_algorithm_by_id,
    get_algorithm_by_uuid,
    get_algorithm_list,
    update_algorithm,
    delete_algorithm,
    increment_downloads,
    increment_calls,
    add_review,
    get_algorithm_reviews,
    get_categories
)

from .log_service import (
    create_log,
    get_logs,
    get_log_sources,
    delete_log,
    clear_logs,
)

from .device_key_binding_service import (
    record_binding,
    get_binding,
)

from .device_command_service import (
    create_command,
    get_command,
    list_commands,
    get_pending_commands,
    mark_delivered,
    mark_result,
    cancel_command
)

__all__ = [
    "create_user",
    "verify_user",
    "get_user_by_id",
    "get_user_by_username",
    "get_user_by_email",
    "update_user_email",
    "reset_password",
    "save_verification_code",
    "verify_and_clear_code",
    "cleanup_pending_user",
    "is_admin",
    "ensure_admin_user",
    "reset_password",
    "create_feedback",
    "get_feedback_by_id",
    "get_all_feedback",
    "create_field",
    "get_field_by_id",
    "update_field",
    "delete_field",
    "create_device",
    "get_device_by_id",
    "update_device",
    "delete_device",
    "restore_device",
    "create_collection_session",
    "get_collection_session_by_id",
    "get_collection_sessions_by_field",
    "update_collection_session",
    "delete_collection_session",
    "get_latest_collection_session_by_field",
    "get_collection_sessions_by_status",
    "get_collection_sessions_with_field_info",
    "count_collection_sessions_with_field_info",
    "get_available_sessions_for_device",
    "auto_complete_expired_sessions",
    "create_raw_data",
    "get_raw_data_by_id",
    "get_raw_data_list_for_frontend",
    "update_processing_status",
    "update_ai_status",
    "add_raw_data_tag",
    "get_raw_data_tags",
    "create_algorithm",
    "get_algorithm_by_id",
    "get_algorithm_by_uuid",
    "get_algorithm_list",
    "update_algorithm",
    "delete_algorithm",
    "increment_downloads",
    "increment_calls",
    "add_review",
    "get_algorithm_reviews",
    "get_categories",
    "create_log",
    "get_logs",
    "get_log_sources",
    "delete_log",
    "clear_logs",
    "create_command",
    "get_command",
    "list_commands",
    "get_pending_commands",
    "mark_delivered",
    "mark_result",
    "cancel_command",
    "record_binding",
    "get_binding",
]