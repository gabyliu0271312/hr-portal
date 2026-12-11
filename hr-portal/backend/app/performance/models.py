"""Persistence models for performance authorization foundations."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, DateTime, FetchedValue, ForeignKey, ForeignKeyConstraint, Identity, Index, Integer, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.db import Base


SYSTEM_ACCOUNT_TYPE_SUPER_ADMIN = "PERFORMANCE_SUPER_ADMIN"
SYSTEM_ACCOUNT_TYPE_ADMIN = "PERFORMANCE_ADMIN"
SUBJECT_TYPE_PORTAL_USER = "PORTAL_USER"
SUBJECT_TYPE_SYSTEM_ACCOUNT = "SYSTEM_ACCOUNT"
SUBJECT_TYPE_EMPLOYEE = "EMPLOYEE"
SCOPE_TYPE_GLOBAL = "GLOBAL"
SCOPE_TYPE_ORG = "ORG"
SCOPE_TYPE_PROJECT = "PROJECT"


class PerformanceSystemAccount(Base):
    __tablename__ = "performance_system_accounts"
    __table_args__ = (
        CheckConstraint(
            "account_type IN ('PERFORMANCE_SUPER_ADMIN', 'PERFORMANCE_ADMIN')",
            name="ck_performance_system_account_type",
        ),
        Index(
            "uq_performance_system_accounts_single_super_admin",
            "account_type",
            unique=True,
            postgresql_where=text("account_type = 'PERFORMANCE_SUPER_ADMIN'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

class PerformanceReportNote(Base):
    __tablename__ = "performance_report_notes"
    __table_args__ = (
        UniqueConstraint("owner_type", "owner_ref", "cycle_id", "entry_key", "project_scope", "section", name="uq_performance_report_note_scope"),
        CheckConstraint("version >= 1", name="ck_performance_report_note_version"),
        CheckConstraint("length(content) <= 2000", name="ck_performance_report_note_content"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    cycle_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_cycles.id", ondelete="CASCADE"), nullable=False)
    entry_key: Mapped[str] = mapped_column(String(32), nullable=False)
    project_scope: Mapped[int] = mapped_column(BigInteger, nullable=False)
    section: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceWorkbenchSetting(Base):
    __tablename__ = "performance_workbench_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    announcement_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceAssessmentMethodSetting(Base):
    __tablename__ = "performance_assessment_method_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    metric_assessment_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceManagerStandardSetting(Base):
    __tablename__ = "performance_manager_standard_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_performance_manager_standard_singleton"),
        CheckConstraint(
            "manager_standard IN ('inservice_direct_underling', 'specific_employee_type_underling')",
            name="ck_performance_manager_standard_value",
        ),
        CheckConstraint(
            "jsonb_typeof(specific_employee_types) = 'array' AND "
            "((manager_standard = 'inservice_direct_underling' AND jsonb_array_length(specific_employee_types) = 0) OR "
            "(manager_standard = 'specific_employee_type_underling' AND jsonb_array_length(specific_employee_types) > 0))",
            name="ck_performance_manager_standard_types",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    manager_standard: Mapped[str] = mapped_column(String(64), nullable=False, default="inservice_direct_underling", server_default="inservice_direct_underling")
    specific_employee_types: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceFilterConditionSetting(Base):
    __tablename__ = "performance_filter_condition_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_performance_filter_condition_singleton"),
        CheckConstraint("jsonb_typeof(filter_conditions) = 'array'", name="ck_performance_filter_condition_array"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    filter_conditions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceDetailFieldSetting(Base):
    __tablename__ = "performance_detail_field_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_performance_detail_field_singleton"),
        CheckConstraint("jsonb_typeof(field) = 'array'", name="ck_performance_detail_field_array"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    field: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceOtherSetting(Base):
    __tablename__ = "performance_other_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_performance_other_settings_singleton"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    calibration_authorization_outside_direct_reports_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    calibration_import_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    performance_coefficient_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    reviewer_360_tags_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    reviewer_360_tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    reviewer_360_tags_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    manual_result_opening_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    overdue_single_submission_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    overdue_voluntary_360_submission_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    cycle_overdue_submission_override_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    authorization_prompt_zh: Mapped[str] = mapped_column(Text, nullable=False, default="请确保授权对象有所选环节的操作资格，避免错误授权泄露敏感数据。", server_default="请确保授权对象有所选环节的操作资格，避免错误授权泄露敏感数据。")
    authorization_prompt_en: Mapped[str] = mapped_column(Text, nullable=False, default="To prevent sensitive data exposure, please ensure that the authorized individuals has permission for the selected steps.", server_default="To prevent sensitive data exposure, please ensure that the authorized individuals has permission for the selected steps.")
    transfer_prompt_zh: Mapped[str] = mapped_column(Text, nullable=False, default="请确保转交对象有所选环节的操作资格，避免错误授权泄露敏感数据。", server_default="请确保转交对象有所选环节的操作资格，避免错误授权泄露敏感数据。")
    transfer_prompt_en: Mapped[str] = mapped_column(Text, nullable=False, default="To prevent sensitive data exposure, please ensure that the transferee has permission for the selected steps.", server_default="To prevent sensitive data exposure, please ensure that the transferee has permission for the selected steps.")
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceOtherPermissionSetting(Base):
    __tablename__ = "performance_other_permission_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hrbp_invisible_scope_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    hrbp_invisible_people: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    hrbp_invisible_rules: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)
    hrbp_permissions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    manager_reminder_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    manager_reminder_node_types: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceNotificationSetting(Base):
    __tablename__ = "performance_notification_settings"
    __table_args__ = (
        CheckConstraint(
            "calibration_delivery_mode IN ('realtime', 'after_calibration')",
            name="ck_performance_notification_calibration_delivery",
        ),
        CheckConstraint(
            "result_change_notification_scope IN ('final_score_grade', 'any_content')",
            name="ck_performance_notification_result_scope",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    feishu_push_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    calibration_delivery_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="realtime", server_default="realtime")
    result_change_notification_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="final_score_grade", server_default="final_score_grade")
    todo_task_notification_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    progress_daily_notification_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    stage_start_notification_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    todo_task_rule: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    progress_daily_rule: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceSubjectVisibilitySetting(Base):
    __tablename__ = "performance_subject_visibility_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rules: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceHrbpPermission(Base):
    __tablename__ = "performance_hrbp_permissions"
    __table_args__ = (
        UniqueConstraint(
            "cycle_ref",
            "hrbp_employee_no",
            name="uq_performance_hrbp_permission_cycle_hrbp",
        ),
        Index("ix_performance_hrbp_permissions_cycle", "cycle_ref"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(
        String(64), ForeignKey("performance_cycles.cycle_ref", ondelete="CASCADE"), nullable=False
    )
    hrbp_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    invisible_people: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceWorkbenchEntry(Base):
    __tablename__ = "performance_workbench_entries"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'inactive')", name="ck_performance_workbench_entry_status"),
        Index("ix_performance_workbench_entries_status_order", "status", "display_order", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    link: Mapped[str] = mapped_column(String(2048), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(128), nullable=True)
    visibility: Mapped[str] = mapped_column(String(128), nullable=False, default="所有人")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceWorkbenchAnnouncement(Base):
    __tablename__ = "performance_workbench_announcements"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'inactive')", name="ck_performance_workbench_announcement_status"),
        Index("ix_performance_workbench_announcements_status_order", "status", "display_order", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    link: Mapped[str] = mapped_column(String(2048), nullable=False)
    cycle_label: Mapped[str] = mapped_column(String(128), nullable=False, default="所有周期")
    cycle_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visibility: Mapped[str] = mapped_column(String(128), nullable=False, default="所有人")
    visibility_roles: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    title_en: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    link_en: Mapped[str] = mapped_column(String(2048), nullable=False, default="", server_default="")
    description: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    description_en: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    image_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("performance_announcement_images.id", ondelete="RESTRICT"), nullable=True)
    image_en_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("performance_announcement_images.id", ondelete="RESTRICT"), nullable=True)
    require_ack: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceAnnouncementImage(Base):
    __tablename__ = "performance_announcement_images"
    __table_args__ = (
        CheckConstraint("octet_length(content) BETWEEN 1 AND 10485760", name="ck_performance_announcement_image_size"),
        CheckConstraint("content_type IN ('image/png', 'image/jpeg')", name="ck_performance_announcement_image_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceAnnouncementAcknowledgement(Base):
    __tablename__ = "performance_announcement_acknowledgements"
    __table_args__ = (
        UniqueConstraint("announcement_id", "employee_no", "cycle_ref", name="uq_performance_announcement_ack"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    announcement_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_workbench_announcements.id", ondelete="CASCADE"), nullable=False)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), ForeignKey("performance_cycles.cycle_ref", ondelete="RESTRICT"), nullable=False)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceRole(Base):
    __tablename__ = "performance_roles"
    __table_args__ = (
        CheckConstraint("role_type IN ('MANAGEMENT', 'ASSESSMENT')", name="ck_performance_roles_role_type"),
        Index("ix_performance_roles_role_type_active", "role_type", "is_active"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    role_type: Mapped[str] = mapped_column(String(16), nullable=False, default="MANAGEMENT", server_default="MANAGEMENT")
    member_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    function_permission_keys: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformancePermission(Base):
    __tablename__ = "performance_permissions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(96), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(96), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceRolePermission(Base):
    __tablename__ = "performance_role_permissions"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("performance_roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("performance_permissions.id", ondelete="CASCADE"),
        primary_key=True,
    )


class PerformanceRoleAssignment(Base):
    __tablename__ = "performance_role_assignments"
    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('PORTAL_USER', 'SYSTEM_ACCOUNT', 'EMPLOYEE')",
            name="ck_performance_role_assignment_subject_type",
        ),
        CheckConstraint(
            "subject_type <> 'EMPLOYEE' OR (subject_employee_no IS NOT NULL AND subject_employee_no <> '' AND scope_type = 'GLOBAL' AND scope_ref = 'GLOBAL')",
            name="ck_performance_role_assignment_employee",
        ),
        CheckConstraint(
            "scope_type IN ('GLOBAL', 'ORG', 'PROJECT')",
            name="ck_performance_role_assignment_scope_type",
        ),
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "role_id",
            "scope_type",
            "scope_ref",
            name="uq_performance_role_assignment_scope",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    subject_employee_no: Mapped[str | None] = mapped_column(String(128))
    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("performance_roles.id", ondelete="CASCADE"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False, default=SCOPE_TYPE_GLOBAL)
    scope_ref: Mapped[str] = mapped_column(String(64), nullable=False, default=SCOPE_TYPE_GLOBAL)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

AUTHORIZATION_SNAPSHOT_STATUS_DRAFT = "DRAFT"
AUTHORIZATION_SNAPSHOT_STATUS_LOCKED = "LOCKED"
DYNAMIC_IDENTITY_TYPE_SELF = "SELF"
DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER = "DIRECT_MANAGER"
DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER = "INDIRECT_MANAGER"
DYNAMIC_IDENTITY_TYPE_HRBP = "HRBP"
DYNAMIC_IDENTITY_TYPE_REVIEWER_360 = "REVIEWER_360"
DYNAMIC_IDENTITY_TYPE_CALIBRATOR = "CALIBRATOR"
DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN = "PROJECT_ADMIN"
DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER = "APPEAL_HANDLER"
DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE = "EMPLOYEE"
DYNAMIC_ASSIGNMENT_ACTOR_TYPE_PORTAL_USER = "PORTAL_USER"
DYNAMIC_ASSIGNMENT_ACTOR_TYPE_SYSTEM_ACCOUNT = "SYSTEM_ACCOUNT"
DYNAMIC_ASSIGNMENT_ACTOR_TYPE_PERFORMANCE_ROLE = "PERFORMANCE_ROLE"
DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE = "EMPLOYEE"
DYNAMIC_ASSIGNMENT_TARGET_TYPE_ORG = "ORG"
DYNAMIC_ASSIGNMENT_TARGET_TYPE_PROJECT = "PROJECT"
DYNAMIC_ASSIGNMENT_SOURCE_SYNC = "SYNC"
DYNAMIC_ASSIGNMENT_SOURCE_MANUAL = "MANUAL"
DYNAMIC_ASSIGNMENT_SOURCE_CONFIGURATION = "CONFIGURATION"


class PerformanceAuthorizationSnapshot(Base):
    __tablename__ = "performance_authorization_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'LOCKED')",
            name="ck_performance_authorization_snapshot_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=AUTHORIZATION_SNAPSHOT_STATUS_DRAFT,
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceAuthorizationSnapshotPerson(Base):
    __tablename__ = "performance_authorization_snapshot_people"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id",
            "employee_no",
            name="uq_performance_authorization_snapshot_person",
        ),
        Index(
            "ix_performance_authorization_snapshot_people_supervisor",
            "snapshot_id",
            "direct_supervisor_employee_no",
        ),
        Index(
            "ix_performance_authorization_snapshot_people_hrbp",
            "snapshot_id",
            "hrbp_employee_no",
        ),
        UniqueConstraint(
            "snapshot_id",
            "portal_user_id",
            name="uq_performance_authorization_snapshot_portal_user",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("performance_authorization_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_roster_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    portal_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    company_org: Mapped[str | None] = mapped_column(String(256), nullable=True)
    bu: Mapped[str | None] = mapped_column(Text, nullable=True)
    department: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_2: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_3: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_4: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_5: Mapped[str | None] = mapped_column(String(256), nullable=True)
    organization_ref: Mapped[str | None] = mapped_column(String(1536), nullable=True)
    direct_supervisor_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direct_supervisor_source_value: Mapped[str | None] = mapped_column(String(256), nullable=True)
    hrbp_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hrbp_source_value: Mapped[str | None] = mapped_column(String(256), nullable=True)
    employee_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employment_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    live_employment_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    job_category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    standard_position: Mapped[str | None] = mapped_column(String(256), nullable=True)
    position_level: Mapped[str | None] = mapped_column(String(128), nullable=True)
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    departure_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_manually_maintained: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceIdentityLink(Base):
    __tablename__ = "performance_identity_links"
    __table_args__ = (
        UniqueConstraint("portal_user_id", name="uq_performance_identity_link_portal_user"),
        UniqueConstraint("employee_no", name="uq_performance_identity_link_employee"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    portal_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceObjectAuthorizationState(Base):
    __tablename__ = "performance_object_authorization_states"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "employee_no", name="uq_performance_object_authorization_state"
        ),
        ForeignKeyConstraint(
            ["snapshot_id", "employee_no"],
            [
                "performance_authorization_snapshot_people.snapshot_id",
                "performance_authorization_snapshot_people.employee_no",
            ],
            name="fk_performance_object_authorization_state_snapshot_person",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("performance_authorization_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    cycle_status: Mapped[str] = mapped_column(String(32), nullable=False)
    node_status: Mapped[str] = mapped_column(String(32), nullable=False)
    record_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceDynamicIdentityAssignment(Base):
    __tablename__ = "performance_dynamic_identity_assignments"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('EMPLOYEE', 'PORTAL_USER', 'SYSTEM_ACCOUNT', 'PERFORMANCE_ROLE')",
            name="ck_performance_dynamic_identity_actor_type",
        ),
        CheckConstraint(
            "identity_type IN ('SELF', 'DIRECT_MANAGER', 'INDIRECT_MANAGER', 'HRBP', "
            "'REVIEWER_360', 'CALIBRATOR', 'PROJECT_ADMIN', 'APPEAL_HANDLER')",
            name="ck_performance_dynamic_identity_type",
        ),
        CheckConstraint(
            "target_type IN ('EMPLOYEE', 'ORG', 'PROJECT')",
            name="ck_performance_dynamic_identity_target_type",
        ),
        CheckConstraint(
            "source_type IN ('SYNC', 'MANUAL', 'CONFIGURATION')",
            name="ck_performance_dynamic_identity_source_type",
        ),
        CheckConstraint(
            "(assigned_by_type IS NULL) = (assigned_by_ref IS NULL)",
            name="ck_performance_dynamic_identity_assigned_by_pair",
        ),
        CheckConstraint(
            "assigned_by_type IS NULL OR assigned_by_type IN "
            "('EMPLOYEE', 'PORTAL_USER', 'SYSTEM_ACCOUNT', 'PERFORMANCE_ROLE')",
            name="ck_performance_dynamic_identity_assigned_by_type",
        ),
        UniqueConstraint(
            "snapshot_id",
            "actor_type",
            "actor_ref",
            "identity_type",
            "target_type",
            "target_ref",
            name="uq_performance_dynamic_identity_scope",
        ),
        Index(
            "ix_performance_dynamic_identity_actor",
            "snapshot_id",
            "actor_type",
            "actor_ref",
            "identity_type",
            "is_active",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("performance_authorization_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    assigned_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assigned_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

PUBLICATION_TRANSFER_ACTOR_TYPES = (
    "EMPLOYEE",
    "PORTAL_USER",
    "SYSTEM_ACCOUNT",
)


class PerformancePublicationTransfer(Base):
    __tablename__ = "performance_publication_transfers"
    __table_args__ = (
        CheckConstraint(
            "transferred_by_type IN ('EMPLOYEE', 'PORTAL_USER', 'SYSTEM_ACCOUNT')",
            name="ck_performance_publication_transfer_actor_type",
        ),
        CheckConstraint(
            "recipient_type IN ('EMPLOYEE', 'PORTAL_USER', 'SYSTEM_ACCOUNT')",
            name="ck_performance_publication_transfer_recipient_type",
        ),
        Index(
            "uq_performance_publication_transfer_active_target",
            "cycle_ref",
            "employee_no",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
        Index(
            "ix_performance_publication_transfer_recipient",
            "cycle_ref",
            "recipient_type",
            "recipient_ref",
            "is_active",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    original_direct_supervisor_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    transferred_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    transferred_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    transferred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceAuthRule(Base):
    __tablename__ = "performance_auth_rules"
    __table_args__ = (
        Index("ix_performance_auth_rules_role_active", "role_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    or_scope: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("performance_roles.id", ondelete="CASCADE"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceAuditEvent(Base):
    __tablename__ = "performance_audit_events"
    __table_args__ = (
        Index(
            "ix_performance_audit_event_cycle_employee",
            "cycle_ref",
            "employee_no",
            "event_at",
        ),
        Index("ix_performance_audit_event_type", "event_type", "event_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    cycle_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subject_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    before_state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    event_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


CYCLE_LOCK_RULE_IMMEDIATE = "IMMEDIATE"
CYCLE_LOCK_RULE_SCHEDULED = "SCHEDULED"
CYCLE_PRE_LOCK_SYNC_MANUAL = "MANUAL"
CYCLE_PRE_LOCK_SYNC_AUTO_DAILY = "AUTO_DAILY"
CYCLE_LEAVER_MODE_CREATE_TASK = "CREATE_TASK"
CYCLE_LEAVER_MODE_REPORT_ONLY = "REPORT_ONLY"
CYCLE_STATUS_DRAFT = "DRAFT"
CYCLE_STATUS_LOCKED = "LOCKED"
PROJECT_STATUS_DRAFT = "DRAFT"
PROJECT_STATUS_STARTING = "STARTING"
PROJECT_STATUS_STARTED = "STARTED"


class PerformanceProject(Base):
    __tablename__ = "performance_projects"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'STARTING', 'STARTED', 'ARCHIVED')", name="ck_performance_project_status"),
        Index("ix_performance_projects_cycle_ref", "cycle_ref"),
        Index("ix_performance_projects_cycle_status", "cycle_ref", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_ref: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), ForeignKey("performance_cycles.cycle_ref", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PROJECT_STATUS_DRAFT)
    administrator_employee_nos: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    unresolved_administrators: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    administrators: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evaluated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceCycle(Base):
    __tablename__ = "performance_cycles"
    __table_args__ = (
        CheckConstraint("lock_rule IN ('IMMEDIATE', 'SCHEDULED')", name="ck_performance_cycle_lock_rule"),
        CheckConstraint("pre_lock_sync_mode IN ('MANUAL', 'AUTO_DAILY')", name="ck_performance_cycle_pre_lock_sync_mode"),
        CheckConstraint("leaver_participation_mode IN ('CREATE_TASK', 'REPORT_ONLY')", name="ck_performance_cycle_leaver_mode"),
        CheckConstraint("overdue_submission_scope IN ('EVALUATION', 'ALL')", name="ck_performance_cycle_overdue_submission_scope"),
        CheckConstraint("status IN ('DRAFT', 'LOCKED')", name="ck_performance_cycle_status"),
        CheckConstraint("end_at > start_at", name="ck_performance_cycle_end_after_start"),
        CheckConstraint("lock_rule = 'IMMEDIATE' OR lock_at IS NOT NULL", name="ck_performance_cycle_scheduled_lock_at"),
        CheckConstraint("jsonb_typeof(semester_diff_rules) = 'array'", name="ck_pm_cycle_comparison_rules"),
        CheckConstraint("comparison_rules_revision >= 0", name="ck_pm_cycle_comparison_revision"),
        CheckConstraint("jsonb_typeof(aggregate_dimension_settings) = 'object'", name="ck_pm_cycle_aggregate_dims_object"),
        CheckConstraint("jsonb_typeof(semester_stages) = 'array'", name="ck_pm_cycle_stages_array"),
        CheckConstraint("semester_stages_revision >= 0", name="ck_pm_cycle_stages_revision"),
        CheckConstraint("lock_policy_version IN (1,2)", name="ck_pm_cycle_lock_policy"),
        CheckConstraint("lock_policy_version = 1 OR (CASE WHEN lock_rule = 'SCHEDULED' AND pre_lock_sync_mode = 'AUTO_DAILY' THEN pre_lock_adjust_until IS NOT NULL AND pre_lock_adjust_until <= lock_at ELSE pre_lock_adjust_until IS NULL END)", name="ck_pm_cycle_adjust_until"),
        Index("ix_performance_cycles_start_at", "start_at"),
        Index("ix_performance_cycles_lock_at", "lock_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    period_year: Mapped[int] = mapped_column(Integer, nullable=False)
    period_type: Mapped[str] = mapped_column(String(32), nullable=False)
    period_subtype: Mapped[str | None] = mapped_column(String(16), nullable=True)
    template_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("performance_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    template_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    semester_diff_rules: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    comparison_rules_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    aggregate_dimension_settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    semester_stages: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    semester_stages_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lock_rule: Mapped[str] = mapped_column(String(16), nullable=False)
    lock_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pre_lock_sync_mode: Mapped[str] = mapped_column(String(16), nullable=False, default=CYCLE_PRE_LOCK_SYNC_MANUAL)
    pre_lock_adjust_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lock_policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    pre_lock_adjusted_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    member_info_frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    leaver_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    leaver_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    leaver_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    leaver_participation_mode: Mapped[str] = mapped_column(String(16), nullable=False, default=CYCLE_LEAVER_MODE_CREATE_TASK)
    allow_delete_360: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    anonymous_360_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=lambda: {"enable": False, "anonymous_object": "", "anonymous_low_limit": 0, "reviewer_tag_visibility_mode": "visibleOverLowLimit"}, server_default='{"enable": false, "anonymous_object": "", "anonymous_low_limit": 0, "reviewer_tag_visibility_mode": "visibleOverLowLimit"}')
    invitation_out_of_range_tips_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=lambda: {"enable": False, "range_count": 0, "tips": {"zh-CN": "", "en-US": ""}}, server_default='{"enable": false, "range_count": 0, "tips": {"zh-CN": "", "en-US": ""}}')
    overdue_submission_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    overdue_submission_scope: Mapped[str] = mapped_column(String(16), nullable=False, default="EVALUATION", server_default="EVALUATION")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=CYCLE_STATUS_DRAFT)
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceCycleProjectManager(Base):
    __tablename__ = "performance_cycle_project_managers"
    __table_args__ = (
        UniqueConstraint("cycle_ref", "target_employee_no", name="uq_performance_cycle_project_manager_target"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(String(64), ForeignKey("performance_cycles.cycle_ref", ondelete="CASCADE"), nullable=False)
    target_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    manager_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceCycleReviewRelationDetail(Base):
    __tablename__ = "performance_cycle_review_relation_details"
    __table_args__ = (
        UniqueConstraint("mapping_id", "project_name_zh", "project_name_en", name="uq_pm_review_relation_project"),
        CheckConstraint("project_name_zh <> '' OR project_name_en <> ''", name="ck_pm_review_relation_project_name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    mapping_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("performance_cycle_project_managers.id", ondelete="CASCADE"), nullable=False,
    )
    project_name_zh: Mapped[str] = mapped_column(String(256), nullable=False)
    project_name_en: Mapped[str] = mapped_column(String(256), nullable=False)
    member_role: Mapped[str | None] = mapped_column(String(128))
    manager_role: Mapped[str | None] = mapped_column(String(128))


class PerformanceTemplateWorkflow(Base):
    """Node-level workflow draft persisted independently from cycle snapshots."""

    __tablename__ = "performance_template_workflows"

    template_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nodes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    content_library: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    cycle_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    project_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceTemplate(Base):
    """Template metadata created before entering the workflow step."""

    __tablename__ = "performance_templates"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="inactive")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    english_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    audience_settings_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    template_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="performance", server_default="performance")
    score_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual", server_default="manual")
    dimensions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    calculation_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    selected_rules: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceMetricField(Base):
    __tablename__ = "performance_metric_fields"
    __table_args__ = (
        UniqueConstraint("name", name="uq_performance_metric_fields_name"),
        UniqueConstraint("display_id", name="uq_performance_metric_fields_display_id"),
        CheckConstraint("field_type IN ('text', 'number', 'percentage', 'person')", name="ck_performance_metric_field_type"),
        CheckConstraint("field_type != 'person' OR is_system", name="ck_performance_metric_field_person_system"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_performance_metric_field_name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(start=9), primary_key=True)
    display_id: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=FetchedValue())
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    field_type: Mapped[str] = mapped_column(String(16), nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceMetricType(Base):
    __tablename__ = "performance_metric_types"
    __table_args__ = (
        UniqueConstraint("name", name="uq_performance_metric_types_name"),
        CheckConstraint("length(btrim(name)) > 0", name="ck_performance_metric_type_name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    field_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class PerformanceReviewRule(Base):
    """Current evaluation rule configuration referenced by review questions."""

    __tablename__ = "performance_review_rules"
    __table_args__ = (
        CheckConstraint(
            "review_type IN ('评级', '评分', '评分映射等级型')",
            name="ck_performance_review_rule_type",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive')",
            name="ck_performance_review_rule_status",
        ),
        Index("ix_performance_review_rules_status_name", "status", "name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    review_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )




class PerformanceTagFillQuestion(Base):
    __tablename__ = "performance_tag_fill_questions"
    __table_args__ = (Index("ix_performance_tag_fill_questions_name", "name"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceResultOpening(Base):
    __tablename__ = "performance_result_openings"
    __table_args__ = (
        UniqueConstraint("project_id", "employee_no", name="uq_performance_result_opening_person"),
        Index("ix_performance_result_openings_cycle", "cycle_ref", "employee_no"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    opened_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    result_version: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    published_position_level: Mapped[str | None] = mapped_column(String(128), nullable=True)


class PerformanceProjectMemberSnapshot(Base):
    __tablename__ = "performance_project_member_snapshots"
    __table_args__ = (
        UniqueConstraint("project_id", "snapshot_version", name="uq_performance_project_member_snapshot_version"),
        Index("ix_performance_project_member_snapshot_project", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_authorization_snapshots.id", ondelete="RESTRICT"), nullable=False)
    source_filter: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceProjectMember(Base):
    __tablename__ = "performance_project_members"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "employee_no", name="uq_performance_project_member_employee"),
        Index("ix_performance_project_members_portal_user", "snapshot_id", "portal_user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_project_member_snapshots.id", ondelete="CASCADE"), nullable=False)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    portal_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    company_org: Mapped[str | None] = mapped_column(String(256), nullable=True)
    bu: Mapped[str | None] = mapped_column(Text, nullable=True)
    department: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_2: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_3: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_4: Mapped[str | None] = mapped_column(String(256), nullable=True)
    department_5: Mapped[str | None] = mapped_column(String(256), nullable=True)
    organization_ref: Mapped[str | None] = mapped_column(String(1536), nullable=True)
    direct_supervisor_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_manager_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    hrbp_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employee_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employment_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    job_category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    standard_position: Mapped[str | None] = mapped_column(String(256), nullable=True)
    position_level: Mapped[str | None] = mapped_column(String(128), nullable=True)
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    shared_result_state: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceProjectNodeSnapshot(Base):
    __tablename__ = "performance_project_node_snapshots"
    __table_args__ = (
        UniqueConstraint("project_id", "node_id", name="uq_performance_project_node_snapshot"),
        Index("ix_performance_project_node_snapshot_project_order", "project_id", "node_order"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    node_id: Mapped[str] = mapped_column(String(128), nullable=False)
    node_type: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    node_order: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceNodeTask(Base):
    __tablename__ = "performance_node_tasks"
    __table_args__ = (
        Index("uq_performance_node_task_generation", "project_id", "member_snapshot_id", "node_snapshot_id", "target_employee_no", "handler_ref", "task_kind", "phase_id", unique=True, postgresql_where=text("revoked_at IS NULL")),
        Index("ix_performance_node_tasks_handler_state", "handler_ref", "status"),
        Index("ix_performance_node_tasks_project_node", "project_id", "node_snapshot_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    member_snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_project_member_snapshots.id", ondelete="RESTRICT"), nullable=False)
    node_snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_project_node_snapshots.id", ondelete="RESTRICT"), nullable=False)
    target_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    handler_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    phase_id: Mapped[str] = mapped_column(String(96), nullable=False, default="", server_default="")
    task_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answers: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    draft_answers: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    actor_drafts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    comparison_state: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    calibration_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calibration_completed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    calibration_rule_completions: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    answer_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class PerformanceLifecycleNotification(Base):
    __tablename__ = "performance_lifecycle_notifications"
    __table_args__ = (
        UniqueConstraint("event_key", name="uq_perf_notice_event"),
        Index("ix_perf_notice_due", "status", "due_at"),
        CheckConstraint("status IN ('pending','dispatching','sent','skipped','unknown')", name="ck_perf_notice_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    event_key: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claim_run_id: Mapped[int | None] = mapped_column(BigInteger)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notification_log_id: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[str | None] = mapped_column(String(64))


class PerformanceComparisonNotification(Base):
    __tablename__ = "performance_comparison_notifications"
    __table_args__ = (
        UniqueConstraint("event_key", name="uq_pm_comparison_notification_event"),
        Index("ix_pm_comparison_notification_due", "status", "next_retry_at"),
        Index("ix_pm_comparison_notification_rule", "cycle_ref", "rule_id"),
        CheckConstraint("status IN ('pending', 'dispatching', 'sent', 'retrying', 'skipped', 'unknown')", name="ck_pm_comparison_notification_status"),
        CheckConstraint("attempts >= 0 AND event_sequence >= 0", name="ck_pm_comparison_notification_counts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="SET NULL"), nullable=True)
    task_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("performance_node_tasks.id", ondelete="SET NULL"), nullable=True)
    recipient_task_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("performance_node_tasks.id", ondelete="SET NULL"), nullable=True)
    recipient_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_key: Mapped[str] = mapped_column(String(256), nullable=False)
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_retry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notification_log_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PerformanceResultReconsideration(Base):
    __tablename__ = "performance_result_reconsiderations"
    __table_args__ = (
        UniqueConstraint("project_id", "employee_no", name="uq_pm_reconsideration_person"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    member_snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_project_member_snapshots.id", ondelete="RESTRICT"), nullable=False)
    node_snapshot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_project_node_snapshots.id", ondelete="RESTRICT"), nullable=False)
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    result_version: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    result_snapshot: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    effective_result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    closed_by_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)


class PerformanceReconsiderationNotification(Base):
    __tablename__ = "performance_reconsideration_notifications"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_pm_reconsideration_notification_task"),
        Index("ix_pm_reconsideration_notification_due", "status", "next_retry_at"),
        CheckConstraint("status IN ('pending', 'sent', 'retrying', 'skipped')", name="ck_pm_reconsideration_notification_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_node_tasks.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_retry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PerformanceNodeTaskAuthorization(Base):
    __tablename__ = "performance_node_task_authorizations"
    __table_args__ = (
        CheckConstraint("authorization_type IN ('AUTHORIZE', 'TRANSFER')", name="ck_pm_task_authorization_type"),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED', 'REPLACED')", name="ck_pm_task_authorization_status"),
        Index("ix_pm_task_authorizations_cycle_status", "cycle_ref", "status", "created_at"),
        Index("ix_pm_task_authorizations_recipient", "recipient_employee_no", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_node_tasks.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("performance_projects.id", ondelete="CASCADE"), nullable=False)
    cycle_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    authorization_type: Mapped[str] = mapped_column(String(16), nullable=False)
    grantor_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_employee_no: Mapped[str] = mapped_column(String(64), nullable=False)
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    authorization_settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", server_default="ACTIVE")
    revoked_by_employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PerformanceReviewQuestion(Base):
    """Review question referencing the latest configuration of one rule."""

    __tablename__ = "performance_review_questions"
    __table_args__ = (
        CheckConstraint(
            "is_sub_question = true OR parent_question_id IS NULL",
            name="ck_performance_review_question_parent",
        ),
        Index("ix_performance_review_questions_parent", "parent_question_id"),
        Index("ix_performance_review_questions_rule", "rule_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_sub_question: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parent_question_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("performance_review_questions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    rule_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("performance_review_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    display_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="标签样式")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_type: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PerformanceFocusGroup(Base):
    """人员组（飞书「人员组管理」页 followGroups 语义）。

    - 归属周期（cycle_ref），按页签区分周期级 / 关联评估项目级
    - 成员以员工编号数组保存（employee_nos），显示名等由前端快照解析
    - 字段对齐飞书列表列：名称 / 人数 / 关联评估项目 / 人员范围设置方式 / 创建人 / 创建时间 / 更新人 / 更新时间
    """
    __tablename__ = "performance_focus_groups"
    __table_args__ = (
        UniqueConstraint(
            "cycle_ref",
            "tab",
            "name",
            name="uq_performance_focus_group_cycle_tab_name",
        ),
        Index("ix_performance_focus_groups_cycle", "cycle_ref", "tab"),
        CheckConstraint(
            "scope_setting_mode IN (0, 1, 2)",
            name="ck_performance_focus_group_scope_setting_mode",
        ),
        CheckConstraint(
            "is_communicate_time = false OR (start_time IS NOT NULL AND end_time IS NOT NULL AND start_time < end_time)",
            name="ck_performance_focus_group_communication_time",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    cycle_ref: Mapped[str] = mapped_column(
        String(64), ForeignKey("performance_cycles.cycle_ref", ondelete="CASCADE"), nullable=False
    )
    tab: Mapped[str] = mapped_column(String(16), nullable=False, default="semester")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    en_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    description: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    followee_user_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    view_permission: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scope_setting_mode: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scope: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    roles_of_managing_scope: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    show_group_tag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tag_color: Mapped[str] = mapped_column(String(32), nullable=False, default="purple-option", server_default="purple-option")
    text_color: Mapped[str] = mapped_column(String(32), nullable=False, default="#2f0080", server_default="#2f0080")
    bg_color: Mapped[str] = mapped_column(String(64), nullable=False, default="rgba(141,85,237,0.2)", server_default="rgba(141,85,237,0.2)")
    is_communicate_time: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    start_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    end_time: Mapped[str | None] = mapped_column(String(32), nullable=True)
    employee_nos: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    scope_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    project_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activity_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_by_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
