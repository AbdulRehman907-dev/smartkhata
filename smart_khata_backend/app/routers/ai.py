import os
import uuid
import tempfile
from datetime import timedelta
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from pymongo.errors import DuplicateKeyError
from app.models.schemas import (VoiceIntentRequest, VoiceIntentResponse, VoiceConfirmRequest, CartVoiceRequest,
                                CartVoiceResponse, utc_now_iso)
from app.auth.dependencies import require_employee_or_owner, require_owner
from app.auth.security import create_access_token, decode_access_token
from app.database import get_database, run_transaction
from app.services.ai_service import VoiceActionChanged, classify_and_execute_intent, transcribe_audio_file
from app.services.cart_voice import interpret_cart_command

router = APIRouter(prefix="/api/ai", tags=["AI Voice Command Interface"])


async def _log_if_unsure(text: str, result: dict, user: dict) -> None:
    """Keeps commands the model was unsure about, for review and retraining
    (added to ml/intent_dataset/field_phrases.jsonl with the right intent)."""
    conf = result.get("confidence")
    if result.get("intent") == "unknown" or (conf is not None and conf < 0.75):
        try:
            await get_database()["voice_feedback"].insert_one({
                "text": text, "predicted": result.get("intent"), "confidence": conf,
                "role": user.get("role"), "reviewed": False, "created_at": utc_now_iso(),
            })
        except Exception:
            pass  # logging must never break a voice command

CONFIRM_WINDOW_SECONDS = 60
MAX_AUDIO_BYTES = 10 * 1024 * 1024  # a voice command is a few seconds of audio


def _response(result: dict) -> VoiceIntentResponse:
    """The engine's result without its internal fields (the signed plan, the 'done' flag)."""
    result.pop("plan", None)
    result.pop("done", None)
    return VoiceIntentResponse(**result)


def _with_action_token(result: dict, text: str, context: dict | None, user: dict) -> dict:
    """Attaches a signed, 60-second action token to a command that changes data.

    Nothing has been written yet: the change is only executed when the client
    sends this token back to /api/ai/confirm (SRS 2.3, FR-05, UC-05). The token
    carries the plan the user was shown (customer, amounts, lines); the
    confirmation is carried out only if the command still gives that plan.
    """
    if result.get("needs_confirmation") and not result.get("refused"):
        result["action_token"] = create_access_token(
            {
                "typ": "voice_action",
                "sub": user["_id"],
                "shop_id": user.get("shop_id"),
                "intent": result["intent"],
                "text": text,
                "context": context or {},
                "plan": result.get("plan"),
                "jti": str(uuid.uuid4()),
            },
            expires_delta=timedelta(seconds=CONFIRM_WINDOW_SECONDS),
        )
    return result


@router.post("/intent", response_model=VoiceIntentResponse)
async def process_text_intent(
    payload: VoiceIntentRequest,
    current_user: dict = Depends(require_employee_or_owner)
):
    result = await classify_and_execute_intent(payload.text, payload.context, user=current_user, execute=False)
    await _log_if_unsure(payload.text, result, current_user)
    return _response(_with_action_token(result, payload.text, payload.context, current_user))


@router.post("/cart", response_model=CartVoiceResponse)
async def cart_command(
    payload: CartVoiceRequest,
    current_user: dict = Depends(require_employee_or_owner)
):
    """Reads one spoken command for the open cart on the New Sale screen and returns the new cart.
    Nothing is saved: the app saves the whole cart as one order once it is confirmed at checkout."""
    cart = [line.model_dump() for line in payload.cart]
    return await interpret_cart_command(payload.text, cart, payload.customer_id, user=current_user,
                                        walk_in_name=payload.walk_in_name, discount=payload.discount,
                                        prefer=payload.prefer.model_dump() if payload.prefer else None)


@router.post("/stt-intent", response_model=VoiceIntentResponse)
async def process_speech_intent(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_employee_or_owner)
):
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio is too large (limit 10 MB).")
    temp_path = os.path.join(tempfile.gettempdir(), f"voice_{uuid.uuid4().hex}.audio")
    with open(temp_path, "wb") as f:
        f.write(data)
    try:
        transcribed_text = transcribe_audio_file(temp_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Audio transcription failed: {str(e)}")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

    result = await classify_and_execute_intent(transcribed_text, user=current_user, execute=False)
    await _log_if_unsure(transcribed_text, result, current_user)
    return _response(_with_action_token(result, transcribed_text, None, current_user))


@router.post("/confirm", response_model=VoiceIntentResponse)
async def confirm_voice_action(
    payload: VoiceConfirmRequest,
    current_user: dict = Depends(require_employee_or_owner)
):
    """Executes a previously proposed voice action after the user confirmed it."""
    claims = decode_access_token(payload.action_token)
    if not claims or claims.get("typ") != "voice_action":
        raise HTTPException(status_code=410, detail="Confirmation expired or invalid. Please say the command again.")
    if claims.get("sub") != current_user["_id"] or claims.get("shop_id") != current_user.get("shop_id"):
        raise HTTPException(status_code=403, detail="This confirmation belongs to another user.")

    jti = claims["jti"]

    async def _execute():
        db = get_database()
        if await db["voice_actions"].find_one({"_id": jti}):
            raise HTTPException(status_code=409, detail="This command has already been carried out.")
        try:
            await db["voice_actions"].insert_one({
                "_id": jti, "intent": claims["intent"], "text": claims["text"],
                "user_id": current_user["_id"], "created_at": utc_now_iso(),
            })
        except DuplicateKeyError:  # a second tap of the same Confirm that reached the check before the first was saved
            raise HTTPException(status_code=409, detail="This command has already been carried out.")
        return await classify_and_execute_intent(
            claims["text"], claims.get("context") or None, user=current_user, execute=True, action_id=jti,
            expected_plan=claims.get("plan"), expected_intent=claims["intent"],
        )

    # Everything runs in one transaction: if the save fails, or the command no longer
    # gives the plan that was confirmed, nothing is written and the token stays usable.
    try:
        result = await run_transaction(_execute)
    except HTTPException:
        raise
    except VoiceActionChanged as e:
        raise HTTPException(status_code=409, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=409, detail=f"Not saved: {e}")
    result["needs_confirmation"] = False
    return _response(result)


@router.get("/feedback")
async def list_unsure_commands(current_user: dict = Depends(require_owner)):
    """Commands the model was unsure about, newest first (owner only)."""
    docs = await get_database()["voice_feedback"].find({}).sort("created_at", -1).to_list(500)
    for d in docs:
        d["id"] = str(d.pop("_id"))
    return docs
