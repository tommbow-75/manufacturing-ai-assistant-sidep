"""Prediction API (D20): raw readings in, failure probability and decision out.

    uvicorn api.main:app                     # local; settings from the environment / .env
    POST /predict  {"readings": [...]}       # 1..PREDICT_MAX_BATCH readings
    GET  /health                             # 200 with a model, 503 without

The API never reads the database: everything it needs is in the request and in the
model folder (MODEL_DIR, default models/). Without a usable model the service still
starts; /health and /predict answer 503 with the reason until a model appears.
"""

# No "from __future__ import annotations" here: FastAPI must see the real PredictRequest
# class (built per app, with its batch limit) in the endpoint signature, not a string.
import logging
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.model_store import ModelStore, ModelUnavailable
from api.schemas import Health, Prediction, PredictResponse, predict_request_model
from common.config import ApiSettings, load_api_settings
from ml.features import RAW_COLUMNS

log = logging.getLogger("uvicorn.error")  # printed with uvicorn's own log lines


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    settings = settings or load_api_settings()
    store = ModelStore(settings.model_dir)
    PredictRequest = predict_request_model(settings.max_batch_size)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:  # load at start-up so the first request is not slow; never fail the start-up
            model = store.get()
            log.info("model %s loaded from %s (threshold %s)", model.version, settings.model_dir, model.threshold)
        except ModelUnavailable as exc:
            log.warning("no model loaded, /predict answers 503 until one is available: %s", exc)
        yield

    app = FastAPI(
        title="Manufacturing AI Assistant - failure prediction",
        version="0.2.2",
        description="Raw sensor readings in, machine-failure probability and decision out (D20).",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.model_store = store

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": [_error(e) for e in exc.errors()]})

    @app.post("/predict", response_model=PredictResponse, responses={503: {"description": "no usable model"}})
    def predict(request: PredictRequest) -> PredictResponse:
        try:
            model = store.get()
        except ModelUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"model not available: {exc}") from None
        X = pd.DataFrame([r.model_dump() for r in request.readings], columns=RAW_COLUMNS)
        proba = model.pipeline.predict_proba(X)[:, 1]
        return PredictResponse(
            model_version=model.version,
            threshold=model.threshold,
            predictions=[
                Prediction(failure_probability=float(p), failure_predicted=bool(p >= model.threshold)) for p in proba
            ],
        )

    @app.get("/health", response_model=Health, responses={503: {"model": Health, "description": "no usable model"}})
    def health():
        try:
            model = store.get()
        except ModelUnavailable as exc:
            body = Health(status="unavailable", model_loaded=False, reason=str(exc))
            return JSONResponse(status_code=503, content=body.model_dump())
        return Health(status="ok", model_loaded=True, model_version=model.version, threshold=model.threshold)

    return app


def _error(error: dict) -> dict:
    """FastAPI's 422 item (loc says which reading and which field), echoing the input only
    when it is a single value: a too-long batch is not sent back to the caller."""
    item = {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
    if not isinstance(error.get("input"), (dict, list)):
        item["input"] = error.get("input")
    if "ctx" in error:
        item["ctx"] = error["ctx"]
    return jsonable_encoder(item)


app = create_app()
