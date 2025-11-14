# file: acrm/schemas.py
from typing import Optional, List, Literal, Dict
from pydantic import BaseModel, EmailStr, constr, Field, validator
from datetime import datetime
from uuid import UUID

# -------------------------
# Authentication / Users
# -------------------------
class MemberRegistrationRequest(BaseModel):
    full_name: constr(min_length=2, max_length=200)
    email: Optional[EmailStr] = None
    phone: constr(regex=r'^\+?[0-9]{7,15}$')  # international format
    password: constr(min_length=8) = Field(..., description="Plain password; will be hashed server-side")
    aadhaar: Optional[constr(regex=r'^\d{12}$')] = Field(None, description="12-digit Aadhaar; will be pseudonymized or encrypted")
    pan: Optional[constr(regex=r'^[A-Z]{5}[0-9]{4}[A-Z]{1}$')] = None
    referral_code: Optional[str] = None
    accept_terms: bool = Field(..., description="User must accept TOS")

    @validator("accept_terms")
    def must_accept_terms(cls, v):
        if not v:
            raise ValueError("Terms of service must be accepted")
        return v


class LoginRequest(BaseModel):
    login: str = Field(..., description="email or phone")
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class MemberResponse(BaseModel):
    member_id: UUID
    full_name: str
    email: Optional[EmailStr] = None
    phone: str
    joined_at: datetime
    kyc_verified: bool = False
    is_active: bool = True


# -------------------------
# Participation / Rounds
# -------------------------
class ParticipationRequest(BaseModel):
    member_id: UUID
    round_id: UUID
    contribution_amount: int = Field(..., gt=0)
    payment_ref: Optional[str] = Field(None, description="Payment gateway txn id (sandbox/live)")
    payment_method: Optional[Literal["razorpay", "paytm", "phonepe", "upi", "bank_transfer"]] = None


class RoundCreateRequest(BaseModel):
    title: constr(min_length=3, max_length=120)
    contribution_amount: int = Field(..., gt=0)
    max_participants: int = Field(..., gt=1)
    start_date: datetime
    frequency_days: int = Field(..., ge=1, description="Days between rounds")
    payout_mode: Literal["lottery", "bidding", "priority"] = "priority"


class RoundResponse(BaseModel):
    round_id: UUID
    title: str
    contribution_amount: int
    max_participants: int
    current_participants: int
    start_date: datetime
    status: Literal["scheduled", "open", "in_progress", "completed", "cancelled"]


class ParticipationResponse(BaseModel):
    participation_id: UUID
    member: MemberResponse
    round_id: UUID
    contribution_amount: int
    paid: bool
    payment_ref: Optional[str]
    joined_at: datetime


# -------------------------
# Payouts / Winner selection
# -------------------------
class PayoutRequest(BaseModel):
    round_id: UUID
    member_id: UUID
    payout_amount: int
    payout_method: Literal["bank", "upi", "wallet"]
    payout_account_id: Optional[str] = None


class PayoutResponse(BaseModel):
    payout_id: UUID
    status: Literal["pending", "processing", "completed", "failed"]
    amount: int
    created_at: datetime
    completed_at: Optional[datetime] = None
    failure_reason: Optional[str] = None


# -------------------------
# KYC / Documents
# -------------------------
class KycUploadRequest(BaseModel):
    member_id: UUID
    id_type: Literal["aadhaar", "pan", "passport", "drivers_license"]
    id_value: Optional[str] = None
    document_url: Optional[str] = None  # link to S3 or secured storage
    otp_verified: Optional[bool] = False


class KycStatusResponse(BaseModel):
    member_id: UUID
    kyc_status: Literal["not_submitted", "pending", "verified", "rejected"]
    kyc_reviewed_at: Optional[datetime] = None
    kyc_notes: Optional[str] = None


# -------------------------
# Payment Webhooks (generic + gateway-specific)
# -------------------------
class PaymentWebhookBase(BaseModel):
    # NOTE: webhooks should be verified using raw request body and headers;
    # this model is for downstream processing after signature verification.
    gateway: Literal["razorpay", "paytm", "phonepe", "custom"]
    event: Optional[str] = None
    payload: Dict = Field(..., description="Parsed JSON payload (use after signature verification)")
    received_at: datetime = Field(default_factory=datetime.utcnow)
    signature: Optional[str] = None
    signature_header: Optional[str] = None
    raw_body: Optional[str] = Field(None, description="Optional raw body string; keep only if necessary and safe")

    @validator("payload")
    def payload_must_be_dict(cls, v):
        if not isinstance(v, dict):
            raise ValueError("payload must be a JSON object")
        return v


class RazorpayWebhookRequest(PaymentWebhookBase):
    gateway: Literal["razorpay"] = "razorpay"
    signature: Optional[str] = Field(None, description="X-Razorpay-Signature header value")


class PaytmWebhookRequest(PaymentWebhookBase):
    gateway: Literal["paytm"] = "paytm"
    signature_header: Optional[str] = Field(None, description="Paytm checksum or header value")


class PhonePeWebhookRequest(PaymentWebhookBase):
    gateway: Literal["phonepe"] = "phonepe"
    signature_header: Optional[str] = Field(None, description="PhonePe signature header value")


# class PaymentWebhookRequest(PaymentWebhookBase):
#     """
#     Common model used by service layer once signature is verified and payload parsed.
#     The FastAPI endpoint should NOT rely on Pydantic to perform raw signature verification —
#     verify signature using raw request bytes + headers first, then construct this model.
#     """
#     pass


# Payment webhook model matching PDF expectations (raw payload string for signature checks)

from typing import Optional, Dict, Literal
from pydantic import BaseModel, Field, validator
from datetime import datetime


class PaymentWebhookBase(BaseModel):
    """
    Base model for payment webhooks **after** receiving raw bytes.
    Note: payload here is the raw request body as a string (exact bytes decoded).
    Signature verification functions in PaymentService expect this raw string.
    """
    gateway: Literal["razorpay", "paytm", "phonepe", "custom"]
    # raw payload string (exact body bytes decoded using the same encoding used when verifying)
    payload: str = Field(..., description="Raw request body as string. Used for signature/HMAC checks.")
    # optional human-friendly event name (may be filled after parsing JSON)
    event: Optional[str] = None
    # the header value used for signature (e.g. X-Razorpay-Signature, X-VERIFY or CHECKSUMHASH)
    signature: Optional[str] = Field(None, description="Signature header value used for HMAC/RSA verification")
    # all headers (optional) — keep only safe fields; used for inspection or other header-based checks
    headers: Optional[Dict] = None
    received_at: datetime = Field(default_factory=datetime.utcnow)

    @validator("payload")
    def payload_must_be_str(cls, v):
        if not isinstance(v, str):
            raise ValueError("payload must be the raw request body string (not parsed JSON)")
        return v


class PaymentWebhookRequest(PaymentWebhookBase):
    """
    Concrete model used by the service layer *after* raw signature verification.
    The FastAPI endpoint should:
      1) read raw body bytes: body_bytes = await request.body()
      2) decode to string (use UTF-8 unless gateway requires otherwise): raw = body_bytes.decode('utf-8')
      3) read signature header from request.headers (exact header name)
      4) call payment_service.verify_signature(raw, signature, gateway) -> bool
      5) if valid: instantiate this model and pass to process_payment_webhook
    """

    # helper factory so route code can construct this model safely and consistently
    @classmethod
    def from_raw(cls, *, gateway: str, body_bytes: bytes, headers: Dict[str, str], signature_header_name: Optional[str] = None) -> "PaymentWebhookRequest":
        """
        Build a PaymentWebhookRequest from raw request bytes + headers.
        - gateway: 'razorpay' | 'paytm' | 'phonepe' | 'custom'
        - body_bytes: raw bytes from FastAPI request.body()
        - headers: request.headers (case-insensitive dict or Starlette headers)
        - signature_header_name: explicit header name to look up signature; if None, tries common defaults
        """
        # decode raw bytes to string — use utf-8 by default (matches PDF expectations)
        try:
            raw = body_bytes.decode("utf-8")
        except Exception:
            # if decoding fails, fallback to latin-1 to preserve bytes-to-str 1:1
            raw = body_bytes.decode("latin-1")

        # canonicalize header lookup case-insensitively
        canonical_headers = {k.lower(): v for k, v in (headers.items() if hasattr(headers, "items") else headers)}

        sig = None
        if signature_header_name:
            sig = canonical_headers.get(signature_header_name.lower())
        else:
            # common header names used by gateways (per PDF)
            sig = (
                canonical_headers.get("x-razorpay-signature")
                or canonical_headers.get("x-verify")
                or canonical_headers.get("x-phonepe-signature")
                or canonical_headers.get("checksumhash")
                or canonical_headers.get("x-paytm-signature")
            )

        return cls(
            gateway=gateway,
            payload=raw,
            signature=sig,
            headers=canonical_headers
        )


# -------------------------
# Errors / Generic
# -------------------------
class ErrorResponse(BaseModel):
    code: int
    message: str
    details: Optional[Dict] = None
