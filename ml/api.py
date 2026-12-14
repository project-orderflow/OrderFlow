"""Local HTTP entry point. Run from the repository root with --app-dir ml."""

from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from customer_request_classifier import Classifier, MAX_BATCH, MAX_LENGTH, validate_text
from priority import get_priority


Text = Annotated[str, Field(min_length=1, max_length=MAX_LENGTH), AfterValidator(validate_text)]


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Text


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    texts: list[Text] = Field(min_length=1, max_length=MAX_BATCH)


class Prediction(BaseModel):
    label: Literal["PAYMENT", "DELIVERY", "RETURN", "PRODUCT", "ACCOUNT", "OTHER"]
    score: float = Field(ge=0, le=1, description="Uncalibrated MLcore activation")
    model_version: Literal["v1", "v2"]


class Triage(Prediction):
    priority: Literal["low", "normal", "high", "urgent"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    with Classifier() as classifier:
        classifier.predict("test")
        app.state.classifier = classifier
        yield


app = FastAPI(title="OrderFlow ML", version="1.0", lifespan=lifespan)


def infer(request, texts):
    try:
        return request.app.state.classifier.predict_batch(texts)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, "MLcore unavailable") from exc


@app.get("/health")
def health(request: Request):
    classifier = request.app.state.classifier
    if not classifier.session.ready:
        raise HTTPException(503, "MLcore unavailable")
    return {"status": "ok", "model_version": classifier.version}


@app.post("/predict", response_model=Prediction)
def predict(ticket: Ticket, request: Request):
    return infer(request, [ticket.text])[0]


@app.post("/predict/batch", response_model=list[Prediction])
def predict_batch(batch: Batch, request: Request):
    return infer(request, batch.texts)


@app.post("/triage", response_model=Triage)
def triage(ticket: Ticket, request: Request):
    result = infer(request, [ticket.text])[0]
    return {**result, "priority": get_priority(ticket.text)}
