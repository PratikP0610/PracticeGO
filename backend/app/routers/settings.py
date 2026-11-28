from typing import Optional, Dict, Any
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from app.database.connection import db
from app.database.repositories.settings import SettingsRepository
from app.services.keychain import keychain_service

router = APIRouter(prefix="/settings", tags=["Application Settings"])

class GeminiConnectionTestRequest(BaseModel):
    api_key: Optional[str] = None

class GeminiConnectionTestResponse(BaseModel):
    success: bool
    code: str
    has_key: bool
    credential_source: str
    model: str
    latency_ms: Optional[int] = None
    http_status: Optional[int] = None
    is_quota_error: bool = False
    is_auth_error: bool = False
    quota_type: Optional[str] = None
    retry_delay: Optional[str] = None
    message: Optional[str] = None
    error_message: Optional[str] = None
    raw_google_error: Optional[Dict[str, Any]] = None

class SettingUpdate(BaseModel):
    key: str
    value: str

class ApiKeyUpdate(BaseModel):
    api_key: str = Field(..., min_length=10, description="Google Gemini API key")

class ApiKeyStatusResponse(BaseModel):
    has_key: bool
    preview: str
    source: str = "none"
    storage: str = "macOS Keychain"

class CloudConsentUpdate(BaseModel):
    consent: bool

class CloudConsentResponse(BaseModel):
    cloud_ai_consent: bool
    disclosed_policy: str = "Approved study material excerpts are transmitted over HTTPS to Google Gemini API only when explicitly consented. Zero cloud storage of files."

@router.get("/cloud-consent", response_model=CloudConsentResponse)
def get_cloud_consent():
    """Returns whether explicit student consent has been granted for cloud AI generation."""
    repo = SettingsRepository(db)
    val = repo.get("cloud_ai_consent", "false")
    is_consented = val.lower() in ("true", "1")
    return CloudConsentResponse(cloud_ai_consent=is_consented)

@router.post("/cloud-consent", response_model=CloudConsentResponse)
def set_cloud_consent(payload: CloudConsentUpdate):
    """Updates student consent for transmitting approved study excerpts to Google Gemini."""
    repo = SettingsRepository(db)
    repo.set("cloud_ai_consent", "true" if payload.consent else "false")
    return CloudConsentResponse(cloud_ai_consent=payload.consent)

@router.get("")
def get_all_settings():
    repo = SettingsRepository(db)
    settings_dict = repo.get_all()
    # Mask any sensitive keys defensively
    redacted = {}
    for k, v in settings_dict.items():
        if any(term in k.lower() for term in ["key", "secret", "token", "password"]) and k != "KEYCHAIN_CONFIGURED":
            redacted[k] = "••••••••"
        else:
            redacted[k] = v
    # Reflect actual keychain status
    redacted["KEYCHAIN_CONFIGURED"] = "true" if keychain_service.has_api_key() else "false"
    return redacted

@router.get("/api-key", response_model=ApiKeyStatusResponse)
def get_api_key_status():
    """
    Returns API key configuration status, source, and masked preview.
    The raw API key is NEVER exposed in the response payload.
    """
    info = keychain_service.get_credential_info()
    return ApiKeyStatusResponse(
        has_key=info["has_key"],
        preview=info["preview"],
        source=info["source"],
        storage=info["storage_description"]
    )

@router.post("/api-key", response_model=ApiKeyStatusResponse)
def configure_api_key(payload: ApiKeyUpdate):
    """
    Stores API key securely in protected vault and macOS Keychain.
    The raw API key is never written to SQLite or logged.
    """
    success = keychain_service.store_api_key(payload.api_key)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to store API key in secure keychain or local vault."
        )
    
    # Update status flag in SQLite
    repo = SettingsRepository(db)
    repo.set("KEYCHAIN_CONFIGURED", "true")
    
    info = keychain_service.get_credential_info()
    return ApiKeyStatusResponse(
        has_key=info["has_key"],
        preview=info["preview"],
        source=info["source"],
        storage=info["storage_description"]
    )

@router.delete("/api-key", response_model=ApiKeyStatusResponse)
def delete_api_key():
    """
    Securely deletes the Gemini API key from both macOS Keychain and protected local vault.
    Updates application settings to reflect that no key is configured.
    """
    keychain_service.delete_api_key()
    repo = SettingsRepository(db)
    repo.set("KEYCHAIN_CONFIGURED", "false")
    info = keychain_service.get_credential_info()
    return ApiKeyStatusResponse(
        has_key=info["has_key"],
        preview=info["preview"],
        source=info["source"],
        storage=info["storage_description"]
    )

@router.post("/test-gemini", response_model=GeminiConnectionTestResponse)
def test_gemini_connection(payload: Optional[GeminiConnectionTestRequest] = None):
    """
    Executes an authoritative live probe to Google Gemini 3.8 Flash to verify:
    - Key presence vs absence (GEMINI_API_KEY_MISSING)
    - Key validity vs invalidity (GEMINI_API_KEY_INVALID)
    - Cloud model reachability & authentication (GEMINI_AUTHENTICATED)
    - Quota availability vs exhaustion (GEMINI_QUOTA_EXCEEDED with metric details)
    - Network connectivity (NETWORK_UNAVAILABLE)
    Supports testing either the actively stored key or an unsaved candidate key.
    """
    candidate_key = payload.api_key if payload else None
    from app.services.providers.gemini_provider import GeminiProvider
    provider = GeminiProvider(model="gemini-3.8-flash")
    result = provider.test_connection(candidate_api_key=candidate_key)
    return GeminiConnectionTestResponse(**result)

@router.get("/runtimes")
def get_runtimes_status():
    """Returns verified system paths and installation status for Java and Node.js runtimes."""
    from app.services.sandbox.runtime_detector import RuntimeDetector
    return RuntimeDetector.get_diagnostics()

@router.post("")
def update_setting(update: SettingUpdate):
    # Prohibit setting raw API keys through generic settings endpoint
    if any(term in update.key.lower() for term in ["gemini_key", "api_key", "secret"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="API keys must be configured via secure /settings/api-key endpoint."
        )
    repo = SettingsRepository(db)
    repo.set(update.key, update.value)
    return {"status": "success", "key": update.key, "value": update.value}
