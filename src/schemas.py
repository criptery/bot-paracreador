"""Strict Pydantic v2 data contracts ('best of Rust in Python') for scripts, maps, queues, and catalog."""

from __future__ import annotations

from typing import Any, Literal

try:
    from pydantic import BaseModel, ConfigDict, Field, field_validator

    PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful fallback if pydantic not yet installed
    BaseModel = object  # type: ignore[misc, assignment]
    PYDANTIC_AVAILABLE = False


if PYDANTIC_AVAILABLE:

    class CountryMapMetaModel(BaseModel):
        model_config = ConfigDict(extra="allow")

        countryName: str = ""
        locationLabel: str = ""
        coordText: str = ""
        epocaText: str = ""
        pinX: float
        pinY: float
        borderSvgPaths: list[str] = Field(default_factory=list)
        arrowStartX: float
        arrowStartY: float
        arrowCtrlX: float
        arrowCtrlY: float

    class SceneModel(BaseModel):
        model_config = ConfigDict(extra="allow")

        index: int = Field(ge=1)
        narracion: str = Field(min_length=1)
        prompt_imagen: str = ""
        prompt_imagen_b: str = ""
        prompt_veo: str = ""
        search_query: str = ""
        capitulo: str = ""
        pie_foto: str = ""
        mismo_protagonista: bool = False
        ubicacion_mapa: str = ""
        is_hero: bool = False

    class ScriptDataModel(BaseModel):
        model_config = ConfigDict(extra="allow")

        topic: str = Field(min_length=1)
        titulo: str = Field(min_length=1)
        video_format: Literal["micro", "short", "long"] = "short"
        visual_style: Literal["auto", "cinematic", "atlas", "retro16", "real", "pokemon"] = "cinematic"
        narrative_tone: str = "tecnico"
        escenas: list[SceneModel] = Field(min_length=1)

    class QueueItemModel(BaseModel):
        model_config = ConfigDict(extra="allow")

        id: str = Field(min_length=1)
        run_id: str = Field(min_length=1)
        title: str = Field(min_length=1)
        step: Literal["video", "stories", "posts"]
        platforms: str = Field(min_length=1)
        due_at: str = Field(min_length=10)
        status: Literal["pending", "done", "failed", "cancelled"] = "pending"
        attempts: int = Field(default=0, ge=0)

        @field_validator("due_at")
        @classmethod
        def _valid_iso_prefix(cls, v: str) -> str:
            if "T" not in v and "-" not in v:
                raise ValueError(f"due_at debe ser ISO-8601 UTC válido: {v!r}")
            return v

    class VideoCatalogRecordModel(BaseModel):
        model_config = ConfigDict(extra="allow")

        run_id: str = Field(min_length=1)
        titulo: str = Field(min_length=1)
        video_format: str = "short"
        status: str = "pending"
        published: dict[str, Any] = Field(default_factory=dict)


def validate_script_data(data: dict[str, Any]) -> dict[str, Any]:
    """Validate script_data against ScriptDataModel (preserves extra keys)."""
    if not PYDANTIC_AVAILABLE:
        return data
    return ScriptDataModel.model_validate(data).model_dump()


def validate_queue_item(item: dict[str, Any]) -> dict[str, Any]:
    """Validate a publish queue entry against QueueItemModel (preserves extra keys)."""
    if not PYDANTIC_AVAILABLE:
        return item
    return QueueItemModel.model_validate(item).model_dump()


def validate_country_map_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """Validate CountryMapMetaModel before passing into Remotion render props."""
    if not PYDANTIC_AVAILABLE:
        return meta
    return CountryMapMetaModel.model_validate(meta).model_dump()


def validate_catalog_record(record: dict[str, Any]) -> dict[str, Any]:
    """Validate a video catalog entry against VideoCatalogRecordModel."""
    if not PYDANTIC_AVAILABLE:
        return record
    return VideoCatalogRecordModel.model_validate(record).model_dump()
