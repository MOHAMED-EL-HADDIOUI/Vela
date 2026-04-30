from fastapi import APIRouter, HTTPException
from vela import dependencies as deps
from vela.auth import TokenRequest, TokenResponse, create_access_token, verify_password

router = APIRouter()

@router.post("/auth/token")
async def auth_token(req: TokenRequest) -> TokenResponse:
    user = deps.users.get(req.username) if deps.users else None
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    expires = 60
    token = create_access_token(user.username, user.tenant_id, user.roles, expires)
    return TokenResponse(
        access_token=token, tenant_id=user.tenant_id, expires_in=expires * 60
    )
