"""应用配置：从 .env 读取所有运行时参数"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "HR Portal"
    APP_ENV: str = Field(default="dev", description="dev | staging | prod")
    API_PREFIX: str = "/api/v1"
    PUBLIC_BASE_URL: str = ""

    DB_HOST: str = "db"
    DB_BIND_HOST: str = "127.0.0.1"
    DB_PORT: int = 5432
    DB_NAME: str = "hr_portal"
    DB_USER: str = "hr_portal"
    DB_PASSWORD: str = "change-me"
    # 供外部 BI/SQL 客户端连接的 PostgreSQL 地址；为空时使用 DB_HOST。
    DB_PUBLIC_HOST: str = ""
    DB_PUBLIC_PORT: int = 5432
    DB_READONLY_CONNECTION_LIMIT: int = 5
    DB_READONLY_STATEMENT_TIMEOUT_SECONDS: int = 60
    DB_READONLY_IDLE_TRANSACTION_TIMEOUT_SECONDS: int = 60

    JWT_SECRET: str = "please-change-in-env"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 480

    ADMIN_INIT_PASSWORD: str = "Admin@2026"

    PERFORMANCE_SUPER_ADMIN_USERNAME: str = "performance-root"
    PERFORMANCE_SUPER_ADMIN_DISPLAY_NAME: str = "绩效超级管理员"
    PERFORMANCE_SUPER_ADMIN_INIT_PASSWORD: str = ""
    PERFORMANCE_DEV_ADMIN_DEBUG: bool = False

    BEISEN_BASE_URL: str = ""
    BEISEN_APP_KEY: str = ""
    BEISEN_APP_SECRET: str = ""

    # 数据源凭证加密 key（Fernet 32-byte base64）—— 生产请改 .env
    SECRET_BOX_KEY: str = "1xGgQjEZi4j-Jy6fLG6_jL5LhJ_NjUUz8jbMTwJ-w1k="

    ORG_ROOT_NAME: str = "创梦天地"

    COST_ALLOCATION_APP_URL: str = "http://192.168.10.13:37800/"
    COST_ALLOCATION_ADMIN_PATH: str = "/admin/workbench"

    # 飞书通知投递保险丝：True 允许真实发送，实际是否发送由「身份管理 → delivery_mode」三态运行时控制
    FEISHU_NOTIFICATION_DELIVERY_ENABLED: bool = False
    FEISHU_SSO_ENABLED: bool = False
    FEISHU_DOCUMENT_TITLE_ENABLED: bool = False
    FEISHU_APP_ID: str = ""
    FEISHU_APP_SECRET: str = ""
    PERFORMANCE_FEISHU_ENABLED: bool = False
    PERFORMANCE_FEISHU_APP_ID: str = ""
    PERFORMANCE_FEISHU_APP_SECRET: str = Field(default="", repr=False)
    PERFORMANCE_FEISHU_REDIRECT_URI: str = ""
    # 绩效「OKR」参考内容的数据源：none（默认，不接入，前端展示空态）/ feishu（飞书 OKR v1 接口）
    PERFORMANCE_OKR_PROVIDER: str = "none"
    # 可选周期白名单（逗号分隔的 period_id），只能收窄项目评估范围
    PERFORMANCE_OKR_PERIOD_IDS: str = ""
    PERFORMANCE_OKR_OFFLINE_ACCESS: bool = False
    PERFORMANCE_OKR_PROFILE_REDIRECT_URI: str = ""
    # 飞书 OAuth 回调地址，必须与开放平台「安全设置-重定向 URL」白名单完全一致
    FEISHU_REDIRECT_URI: str = "http://localhost:8080/auth/feishu/callback"
    # 飞书事件回调验证 Token（开放平台「事件订阅-Encrypt Key」/Verification Token）
    FEISHU_VERIFICATION_TOKEN: str = ""
    # 飞书事件回调最大时间偏差（秒），防重放
    FEISHU_CALLBACK_MAX_TIMESTAMP_DIFF: int = 300
    # ?? Bot ??????????????? AI ??????????
    FEISHU_BOT_ENABLED: bool = False
    # ???????????????????allowlist ?? Portal user_id?
    FEISHU_EMPLOYEE_PROFILE_ENABLED: bool = False
    FEISHU_EMPLOYEE_PROFILE_ALLOWED_USER_IDS: str = ""

    LOGIN_FAIL_LIMIT: int = 5
    LOGIN_LOCK_MINUTES: int = 15

    # 数据仓库二期灰度开关（Q0002）
    WAREHOUSE_PHASE2_ENABLED: bool = True
    WAREHOUSE_FEATURE_QUALITY_RULES: bool = True
    WAREHOUSE_FEATURE_LINEAGE: bool = True
    WAREHOUSE_FEATURE_UCP_PROXY: bool = False
    CC_COMPARISON_PIPELINE: str = ""
    CC_COMPARISON_PIN: str = ""
    WAREHOUSE_FEATURE_MODELING_V2: bool = False
    WAREHOUSE_FEATURE_MONITORING: bool = False
    WAREHOUSE_FEATURE_LAYER_ENHANCEMENT: bool = True
    WAREHOUSE_FEATURE_ODS_DWD_AUTOMATION: bool = False
    WAREHOUSE_FEATURE_METRIC_AUTOMATION: bool = False
    WAREHOUSE_FEATURE_L4_FULL_AUTO: bool = False

    # Excel 公式编译器灰度开关（AST0001+、AST0019）
    # ast | legacy | ast_with_legacy_fallback
    FORMULA_COMPILER_ENGINE: str = "ast"

    # Employee-profile controlled rollout. All three values must be valid for access.
    EMPLOYEE_PROFILE_ENABLED: bool = False
    EMPLOYEE_PROFILE_ALLOWED_USER_IDS: str = ""
    EMPLOYEE_PROFILE_EXPIRES_AT: str = ""

    # Shared across channels and enforced after a target capability gate succeeds.
    AI_CAPABILITY_RATE_LIMIT_MAX_REQUESTS: int = 20
    AI_CAPABILITY_RATE_LIMIT_WINDOW_SECONDS: int = 300
    AI_CONTROLLED_ACTION_AUDIT_RETENTION_DAYS: int = 180
    AI_CONTROLLED_ACTION_STATE_RETENTION_DAYS: int = 7
    AI_CONTROLLED_ACTION_TTL_SECONDS: int = 300

    @property
    def formula_ast_enabled(self) -> bool:
        return self.FORMULA_COMPILER_ENGINE in ("ast", "ast_with_legacy_fallback")

    @property
    def formula_ast_with_fallback(self) -> bool:
        return self.FORMULA_COMPILER_ENGINE == "ast_with_legacy_fallback"

    @property
    def db_url_async(self) -> str:
        return (
            f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    @property
    def db_url_sync(self) -> str:
        return (
            f"postgresql+psycopg2://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
