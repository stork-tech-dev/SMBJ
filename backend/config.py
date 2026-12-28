"""
Configuración central de la aplicación.

Todas las variables de entorno se declaran acá y en ningún otro lado.
Ningún módulo debe leer os.environ directamente: siempre importar
`settings` desde este archivo.
"""

from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Variables de entorno tipadas y validadas al arranque."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Aplicación ---
    APP_NAME: str = "Soleil ERP"
    APP_ENV: str = "development"  # development | production
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # URL pública del sistema. Se usa para armar los links de los emails.
    APP_URL: str = "http://localhost:8000"

    # --- Zona horaria del negocio (UTC-03:00, Argentina) ---
    TIMEZONE: str = "America/Argentina/Buenos_Aires"

    # --- Base de datos ---
    POSTGRES_USER: str = "soleil"
    POSTGRES_PASSWORD: str = "soleil"
    POSTGRES_DB: str = "soleil"
    POSTGRES_HOST: str = "db"
    POSTGRES_PORT: int = 5432

    # Si se define DATABASE_URL explícitamente, tiene prioridad sobre
    # las variables sueltas de arriba.
    DATABASE_URL_OVERRIDE: str | None = Field(default=None, alias="DATABASE_URL")

    # --- JWT (usado a fondo en el módulo 02) ---
    JWT_SECRET: str = "cambiar-esta-clave-en-produccion"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_MINUTES: int = 30
    JWT_REFRESH_TOKEN_DAYS: int = 7

    # Cuánto se tolera sin actividad antes de cerrar la sesión.
    #
    # Es una constante APARTE de `JWT_ACCESS_TOKEN_MINUTES` aunque hoy valgan
    # lo mismo: una dice cuánto vale un token y la otra cuánta inactividad se
    # acepta. Confundirlas fue exactamente lo que dejó la sesión sin vencer —
    # los 30 minutos eran la vida del access token, que el middleware renovaba
    # en silencio con el refresh de 7 días.
    #
    # Tiene que ser >= al access token: si fuera menor, un token todavía
    # vigente dejaría entrar después de vencida la ventana. Lo cuida
    # `test_el_access_no_puede_durar_mas_que_la_ventana`.
    SESION_INACTIVIDAD_MINUTOS: int = 30
    JWT_COOKIE_NAME: str = "soleil_access_token"
    JWT_REFRESH_COOKIE_NAME: str = "soleil_refresh_token"
    # Secure=True exige HTTPS: se activa solo en producción.
    COOKIE_SECURE: bool = False

    # --- Identificación de dispositivos (módulo 03b) ---
    DEVICE_COOKIE_NAME: str = "device_uuid"
    DEVICE_COOKIE_MAX_AGE: int = 60 * 60 * 24 * 365 * 5  # 5 años
    DEVICE_FINGERPRINT_HEADER: str = "X-Device-Fingerprint"
    # Se puede apagar el middleware de dispositivos (los tests lo hacen para
    # no crear filas fuera de su transacción).
    DEVICE_MIDDLEWARE_ENABLED: bool = True

    # --- Gestión de la base de datos (Ajustes) ---
    # Segunda clave que pide la sección de importaciones masivas, además de
    # la sesión de Cuenta Maestra. Vive solo en el entorno: sin definir, la
    # sección queda deshabilitada (503) en lugar de abrirse con un default.
    CLAVE_GESTION_BD: str | None = None
    # Cuánto dura el permiso después de ingresar la clave.
    GESTION_BD_MINUTOS: int = 15
    GESTION_BD_COOKIE_NAME: str = "soleil_gestion_bd"

    # --- CORS ---
    # Lista separada por comas en el .env: "http://localhost:8000,http://localhost"
    CORS_ORIGINS: str = "http://localhost:8000,http://localhost"

    # --- SMTP (recuperación de contraseña, módulo 02) ---
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str = "no-reply@soleil.local"
    SMTP_TLS: bool = True

    # --- Mails de gift cards (sesión 12) ---
    # postmark | smtp. Con smtp no se informan rebotes (solo para desarrollo).
    # Si el proveedor elegido no está configurado, el mail se escribe en el log.
    EMAIL_PROVEEDOR: str = "postmark"
    POSTMARK_SERVER_TOKEN: str | None = None
    # Secreto del webhook de entregas y rebotes: en Postmark va como header
    # personalizado `X-Webhook-Token` de /api/v1/webhooks/email, no en la URL
    # (queda en los logs). Sin definir, el webhook no existe (404).
    EMAIL_WEBHOOK_TOKEN: str | None = None
    GIFTCARD_MAIL_FROM: str = "giftcard@soleilbijouterie.com"
    # Clave Fernet (base64 de 32 bytes) para guardar la clave de la gift card
    # cifrada y poder reenviar el mismo PDF. Vive solo en el entorno: sin
    # definir no se pueden emitir gift cards (503). Se genera con
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    GIFTCARD_CLAVE_KEY: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL(self) -> str:
        """URL de conexión a PostgreSQL para SQLAlchemy."""
        if self.DATABASE_URL_OVERRIDE:
            return self.DATABASE_URL_OVERRIDE
        return (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def CORS_ORIGINS_LIST(self) -> list[str]:
        """CORS_ORIGINS parseado como lista."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def TZ(self) -> ZoneInfo:
        """Zona horaria del negocio como objeto ZoneInfo."""
        return ZoneInfo(self.TIMEZONE)


@lru_cache
def get_settings() -> Settings:
    """Instancia única de Settings (cacheada)."""
    return Settings()


settings = get_settings()
